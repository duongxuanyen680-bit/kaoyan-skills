"""Offline single-file HTML builder with content-hash --if-stale and atomic publish."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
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

GENERATED_MARKER = "<!-- KAOYAN-DASHBOARD-GENERATED -->"
META_RE = re.compile(r"<!-- KAOYAN-DASHBOARD-META: (\{.*?\}) -->", re.S)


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

    fingerprint_payload = {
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
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _read_existing_meta(out_path: Path) -> tuple[bool, dict[str, Any] | None]:
    if not out_path.is_file():
        return False, None
    txt = out_path.read_text(encoding="utf-8", errors="replace")
    if GENERATED_MARKER not in txt:
        raise BuildError(f"拒绝覆盖非 kaoyan-dashboard 生成的现有文件：{out_path}")
    m = META_RE.search(txt)
    if not m:
        return True, None
    try:
        return True, json.loads(m.group(1))
    except json.JSONDecodeError:
        return True, None


@contextmanager
def _build_lock(out_dir: Path, timeout_s: float = 3.0):
    out_dir.mkdir(parents=True, exist_ok=True)
    lock_path = out_dir / ".dashboard.lock"
    deadline = time.monotonic() + timeout_s
    fd = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise BuildError(f"无法获取看板构建锁：{lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        try:
            lock_path.unlink()
        except OSError:
            pass


def _atomic_write(path: Path, text: str) -> None:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as fh:
            tmp = fh.name
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def build_dashboard(cfg: dict[str, Any], *, if_stale: bool = False) -> tuple[str, dict[str, Any]]:
    out_path: Path = cfg["dashboard"]["output"]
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
        meta_comment = f"<!-- KAOYAN-DASHBOARD-META: {json.dumps(meta_obj, ensure_ascii=False)} -->"

        html = template
        for token, payload in (
            ("<!--META-->", meta_comment),
            ("/*KATEX_CSS*/", katex_css),
            ("/*KATEX_JS*/", katex_js),
            ("<!--DATA-->", f"<script>window.DATA = {data_js};</script>"),
        ):
            if token not in html:
                raise BuildError(f"模板缺少占位标记：{token}")
            html = html.replace(token, payload, 1)

        if GENERATED_MARKER not in html:
            raise BuildError("模板缺少生成器标识标记。")

        _atomic_write(out_path, html)
        return "BUILT", model
