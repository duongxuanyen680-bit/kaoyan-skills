"""Offline single-file HTML builder with content-hash --if-stale and atomic publish."""

from __future__ import annotations

import base64
import contextlib
import ctypes
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .adapters import (
    SourceTracker,
    load_major,
    load_math,
    load_politics,
    load_reading,
    load_vocab,
    load_weekly,
    load_writing,
)
from .metrics import build_view_model

SKILL_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_PATH = SKILL_ROOT / "assets" / "template.html"
KATEX_DIR = SKILL_ROOT / "assets" / "katex"

BUILDER_VERSION = "2"
GENERATED_MARKER = "<!-- KAOYAN-DASHBOARD-GENERATED -->"
META_RE = re.compile(r"<!-- KAOYAN-DASHBOARD-META: (\{.*?\}) -->", re.S)
_META_HEAD_BYTES = 16384


class BuildError(RuntimeError):
    """Raised when build refuses to overwrite a foreign file or lock times out."""


def collect_data(cfg: dict[str, Any]) -> tuple[dict[str, Any], str]:
    tracker = SourceTracker()
    enabled = set(cfg["enabled_subjects"])
    stores = cfg["stores"]
    as_of = cfg["as_of"]

    loaders = {
        "math": lambda: load_math(stores["math"], tracker, as_of),
        "vocab": lambda: load_vocab(stores["vocab"], tracker, as_of),
        "reading": lambda: load_reading(stores["reading"], tracker, as_of),
        "writing": lambda: load_writing(stores["writing"], tracker, as_of),
        "politics": lambda: load_politics(stores["politics"], tracker, as_of),
        "major": lambda: load_major(stores["major"], tracker, as_of),
    }
    loaded: dict[str, dict[str, Any]] = {}
    for subj, fn in loaders.items():
        if subj in enabled:
            loaded[subj] = fn()
    weekly = load_weekly(cfg["weekly_output_dir"], tracker, as_of, cfg["cooldown_days"])

    # Include configured resources existence + template + KaTeX asset digests so changes trigger rebuild under --if-stale.
    for res in cfg["dashboard"]["resources"]:
        tracker.record_state(f"resource:{res['id']}", f"{res['rel_path']}:{res['exists']}")
    tracker.record_bytes("asset:template.html", TEMPLATE_PATH.read_bytes())
    tracker.record_bytes("asset:katex.min.js", (KATEX_DIR / "katex.min.js").read_bytes())
    tracker.record_bytes("asset:katex.min.css", (KATEX_DIR / "katex.min.css").read_bytes())
    fonts_dir = KATEX_DIR / "fonts"
    if fonts_dir.is_dir():
        for fp in sorted(fonts_dir.glob("*.woff2")):
            tracker.record_bytes(f"asset:katex/fonts/{fp.name}", fp.read_bytes())

    fingerprint_payload = {
        "builder_version": BUILDER_VERSION,
        "as_of": cfg["as_of_str"],
        "config": cfg["raw_hash_subset"],
        "files": tracker.digest_map(),
    }
    input_hash = hashlib.sha256(
        json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    model = build_view_model(cfg, loaded, weekly)
    model["input_hash"] = input_hash
    return model, input_hash


def _inline_katex_css() -> str:
    css = (KATEX_DIR / "katex.min.css").read_text(encoding="utf-8")
    fonts_dir = KATEX_DIR / "fonts"

    def repl(match: re.Match[str]) -> str:
        fname = match.group(1)
        fpath = fonts_dir / fname
        if not fpath.is_file():
            raise BuildError(f"缺少离线 KaTeX 字体文件：{fpath}")
        b64 = base64.b64encode(fpath.read_bytes()).decode("ascii")
        return f'src:url("data:font/woff2;base64,{b64}") format("woff2")'

    pattern = re.compile(
        r'src:url\(fonts/([^)]+\.woff2)\) format\("woff2"\)(?:,url\([^)]+\) format\("[^"]+"\))*'
    )
    inlined, count = pattern.subn(repl, css)
    if count == 0:
        raise BuildError("未能内联 KaTeX WOFF2 字体，请检查 katex.min.css。")
    return inlined


def _safe_json_for_script(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _read_existing_meta(out_path: Path) -> tuple[bool, dict[str, Any] | None]:
    if out_path.exists() and out_path.is_dir():
        raise BuildError(f"输出路径是目录而非文件：{out_path}")
    if not out_path.is_file():
        return False, None
    with out_path.open("rb") as fh:
        head = fh.read(_META_HEAD_BYTES)
    txt = head.decode("utf-8", errors="replace")
    if GENERATED_MARKER not in txt:
        raise BuildError(f"拒绝覆盖非 kaoyan-dashboard 生成的现有文件：{out_path}")
    m = META_RE.search(txt)
    if not m:
        return True, None
    try:
        parsed = json.loads(m.group(1))
        return True, parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return True, None


# >>> SHARED: file_lock_atomic >>>
def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == 259
                return False
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _read_lock_pid(lock_path: Path) -> int | None:
    try:
        raw = lock_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and isinstance(obj.get("pid"), int) and not isinstance(obj.get("pid"), bool):
            return obj["pid"]
    except (ValueError, json.JSONDecodeError):
        pass
    first = raw.splitlines()[0].strip()
    if first.isdigit():
        return int(first)
    return None


def _try_reclaim_stale_lock(lock_path: Path, stale_seconds: float) -> bool:
    pid = _read_lock_pid(lock_path)
    if pid is not None and pid != os.getpid() and not _pid_is_alive(pid):
        try:
            lock_path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
    if pid is None:
        try:
            age = time.time() - lock_path.stat().st_mtime
        except OSError:
            return True
        if age >= stale_seconds:
            try:
                lock_path.unlink(missing_ok=True)
                return True
            except OSError:
                return False
    return False


@contextlib.contextmanager
def _file_lock(lock_path: Path, *, timeout: float = 5.0, stale_seconds: float = 120.0):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    fd: int | None = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):
            if _try_reclaim_stale_lock(lock_path, stale_seconds):
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"无法获取写锁：{lock_path}（请确认无其他进程正在写入）")
            time.sleep(0.05)
    try:
        payload = json.dumps({"pid": os.getpid(), "created": round(time.time(), 3)}) + "\n"
        os.write(fd, payload.encode("utf-8"))
        os.close(fd)
        fd = None
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
# <<< SHARED: file_lock_atomic <<<


@contextmanager
def _build_lock(out_dir: Path, timeout_s: float = 3.0):
    try:
        with _file_lock(out_dir / ".dashboard.lock", timeout=timeout_s):
            yield
    except TimeoutError as exc:
        raise BuildError(f"无法获取看板构建锁：{exc}") from exc


def build_dashboard(cfg: dict[str, Any], *, if_stale: bool = False) -> tuple[str, dict[str, Any]]:
    out_path: Path = cfg["dashboard"]["output"]
    if out_path.exists() and out_path.is_dir():
        raise BuildError(f"输出路径是目录而非文件：{out_path}")
    with _build_lock(out_path.parent):
        existed, old_meta = _read_existing_meta(out_path)
        model, input_hash = collect_data(cfg)
        if if_stale and existed and isinstance(old_meta, dict):
            if old_meta.get("input_hash") == input_hash and old_meta.get("as_of") == cfg["as_of_str"]:
                return "UP_TO_DATE", model

        template = TEMPLATE_PATH.read_text(encoding="utf-8")
        katex_css = _inline_katex_css()
        katex_js = (KATEX_DIR / "katex.min.js").read_text(encoding="utf-8").replace("</script", "<\\/script")
        data_js = _safe_json_for_script(model)
        meta_obj = {
            "view_schema": model["view_schema"],
            "as_of": model["as_of"],
            "built_at": model["built_at"],
            "input_hash": input_hash,
            "workspace_name": model["workspace_name"],
        }
        meta_json = (
            json.dumps(meta_obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
        )
        meta_comment = f"<!-- KAOYAN-DASHBOARD-META: {meta_json} -->"

        replacements = {
            "<!--META-->": meta_comment,
            "/*KATEX_CSS*/": katex_css,
            "/*KATEX_JS*/": katex_js,
            "<!--DATA-->": f"<script>window.DATA = {data_js};</script>",
        }
        for token in replacements:
            if token not in template:
                raise BuildError(f"模板缺少占位标记：{token}")
        token_re = re.compile("|".join(re.escape(k) for k in replacements))
        seen_tokens: set[str] = set()

        def _sub_once(match: re.Match[str]) -> str:
            tok = match.group(0)
            if tok in seen_tokens:
                return tok
            seen_tokens.add(tok)
            return replacements[tok]

        html = token_re.sub(_sub_once, template)

        if GENERATED_MARKER not in html:
            raise BuildError("模板缺少生成器标识标记。")

        _atomic_write_text(out_path, html)
        return "BUILT", model
