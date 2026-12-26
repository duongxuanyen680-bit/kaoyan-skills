#!/usr/bin/env python3
"""Maintain the pure-local Math mistake store (authoritative CSV + Markdown + JSON).

Default store directory resolution:
  1. --store-dir CLI flag
  2. KAOYAN_MATH_DATA_DIR environment variable
  3. Active profile.json paths.math_dir
  4. <skill-root>/data

Usage:
  Apply validated manifest (writes rows, bodies, stems, reports, CSVs, index, and readback check):
    python -B scripts/local_store.py --manifest manifest.json [--target-table 数学真题错题复盘记录]
  Save/merge rows:
    python -B scripts/local_store.py --table 数学错题复盘记录=rows.json
  Check missing bodies/stems/reports:
    python -B scripts/local_store.py --check
  Record whole-paper score estimate (or actual score):
    python -B scripts/local_store.py --score 2024 118 126 2026-10-11 --exam 数学二 --basis "选填 70/80，解答 48-56/70" [--real]
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import ctypes
import hashlib
import io
import json
import math
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SKILL_ROOT = Path(__file__).resolve().parents[1]


# >>> SHARED: profile_validation >>>
PROFILE_STRUCTURE_KEYS = {
    "schema", "paths", "enabled_subjects", "exam_profile", "presets",
    "defaults", "weekly_review", "dashboard", "integrations",
}
_PROFILE_DICT_KEYS = (
    "paths", "presets", "exam_profile", "defaults",
    "weekly_review", "dashboard", "integrations",
)


def _validate_profile_obj(
    cfg: object,
    p: Path,
    *,
    explicit: bool,
    error_cls: type[BaseException] = SystemExit,
) -> dict | None:
    if not isinstance(cfg, dict):
        if explicit:
            raise error_cls(f"错误：显式指定的配置文件内容必须是 JSON 对象：{p}")
        return None
    if "schema" in cfg and cfg["schema"] not in (None, ""):
        if not (isinstance(cfg["schema"], str) and cfg["schema"].startswith("kaoyan-skills-profile")):
            if explicit:
                raise error_cls(
                    f"错误：{p} 的 schema 为 {cfg['schema']!r}，属于其他工具产物而非工作区 profile.json；请改传工作区的 profile.json。"
                )
            return None
    is_profile = bool(set(cfg) & PROFILE_STRUCTURE_KEYS)
    if "profile_path" in cfg and not is_profile:
        if explicit:
            raise error_cls(
                f"错误：{p} 是活动配置指针文件（仅含 profile_path），不是 profile.json。"
                f"请将 KAOYAN_PROFILE 指向 {cfg['profile_path']}，或改用 KAOYAN_PROFILE_POINTER。"
            )
        return None
    if not is_profile:
        if explicit:
            raise error_cls(f"错误：显式指定的配置文件不是有效的 kaoyan-skills profile.json（缺少配置字段）：{p}")
        return None
    for k in _PROFILE_DICT_KEYS:
        val = cfg.get(k)
        if val is not None and not isinstance(val, dict):
            if explicit:
                raise error_cls(f"错误：配置文件 {p} 的 {k} 字段必须是 JSON 对象，当前为 {type(val).__name__}")
            return None
    es = cfg.get("enabled_subjects")
    if es is not None and not isinstance(es, list):
        if explicit:
            raise error_cls(f"错误：配置文件 {p} 的 enabled_subjects 字段必须是列表，当前为 {type(es).__name__}")
        return None
    return cfg
# <<< SHARED: profile_validation <<<


# >>> SHARED: resolve_tz >>>
_FIXED_TZ_OFFSETS: dict[str, int] = {
    "UTC": 0,
    "GMT": 0,
    "Etc/UTC": 0,
    "Etc/GMT": 0,
    "Asia/Shanghai": 8,
    "Asia/Chongqing": 8,
    "Asia/Hong_Kong": 8,
    "Asia/Taipei": 8,
    "Asia/Singapore": 8,
    "Asia/Macau": 8,
    "Asia/Tokyo": 9,
    "Asia/Seoul": 9,
    "CST": 8,
    "Pacific/Kiritimati": 14,
}


def _resolve_tz(tz_name: str):
    tz_clean = (tz_name or "").strip()
    if not tz_clean:
        return None
    try:
        return ZoneInfo(tz_clean)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        pass
    if tz_clean in _FIXED_TZ_OFFSETS:
        return timezone(timedelta(hours=_FIXED_TZ_OFFSETS[tz_clean]))
    m = re.fullmatch(r"Etc/GMT([+-])(\d{1,2})", tz_clean)
    if m:
        sign = -1 if m.group(1) == "+" else 1
        hours = int(m.group(2))
        if hours < 24:
            return timezone(timedelta(hours=sign * hours))
        return None
    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", tz_clean, re.I)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        mins = int(m.group(3) or "0")
        total_min = hours * 60 + mins
        if mins < 60 and total_min < 24 * 60:
            return timezone(timedelta(minutes=sign * total_min))
        return None
    return None
# <<< SHARED: resolve_tz <<<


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


# >>> SHARED: profile_discovery >>>
def _default_pointer_path() -> Path:
    pointer_env = (os.environ.get("KAOYAN_PROFILE_POINTER") or "").strip()
    return (
        Path(pointer_env).expanduser()
        if pointer_env
        else Path.home() / ".config/kaoyan-skills/active-profile.json"
    )


def _load_profile_with_origin(
    explicit_path: str | None = None,
    *,
    strict_explicit: bool = True,
    error_cls: type[BaseException] = SystemExit,
) -> tuple[dict | None, Path | None, str]:
    cli_raw = (explicit_path or "").strip() if explicit_path is not None else ""
    env_raw = (os.environ.get("KAOYAN_PROFILE") or "").strip()
    target_raw = cli_raw or env_raw
    if target_raw:
        origin = "cli" if cli_raw else "env"
        label = "命令行 --config" if cli_raw else "环境变量 KAOYAN_PROFILE"
        p = Path(target_raw).expanduser()
        if not p.is_file():
            if strict_explicit:
                raise error_cls(f"错误：显式指定的配置文件不存在：{p}")
            return None, None, "none"
        try:
            cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            if strict_explicit:
                raise error_cls(f"错误：{label}无法解析：{p}（{exc}）") from exc
            return None, None, "none"
        valid = _validate_profile_obj(cfg, p, explicit=strict_explicit, error_cls=error_cls)
        if valid is None:
            return None, None, "none"
        return valid, p.resolve(), origin

    candidates: list[tuple[Path, str]] = [(Path.cwd() / "profile.json", "cwd")]
    pointer = _default_pointer_path()
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and data.get("profile_path"):
                candidates.append((Path(str(data["profile_path"])).expanduser(), "pointer"))
        except (OSError, json.JSONDecodeError):
            pass

    seen: set[Path] = set()
    for p, origin in candidates:
        if not p.is_file():
            continue
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        try:
            raw = json.loads(rp.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        valid = _validate_profile_obj(raw, rp, explicit=False, error_cls=error_cls)
        if valid is not None:
            return valid, rp, origin
    return None, None, "none"


def _load_active_profile(
    *,
    strict_explicit: bool = True,
    error_cls: type[BaseException] = SystemExit,
) -> tuple[dict, Path] | None:
    cfg, path, _ = _load_profile_with_origin(
        None,
        strict_explicit=strict_explicit,
        error_cls=error_cls,
    )
    if cfg is None or path is None:
        return None
    return cfg, path
# <<< SHARED: profile_discovery <<<


def _resolve_store_dir(*, allow_missing_path: bool = False) -> Path:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile(strict_explicit=True) if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_MATH_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = loaded_explicit if explicit_prof else _load_active_profile(strict_explicit=True)
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("math_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
        if explicit_prof and not allow_missing_path:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.math_dir，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json、设置 KAOYAN_MATH_DATA_DIR 或传入 --store-dir。"
            )
    return SKILL_ROOT / "data"


def _now_iso() -> str:
    loaded = _load_active_profile(strict_explicit=False)
    tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai") if loaded else "Asia/Shanghai"
    tz = _resolve_tz(tz_name) or _resolve_tz("Asia/Shanghai") or timezone(timedelta(hours=8))
    return datetime.now(tz).isoformat(timespec="seconds")


def __getattr__(name: str):
    if name in {"DEFAULT_STORE", "DEFAULT_STORE_DIR"}:
        return _resolve_store_dir(allow_missing_path=True)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

COLS = [
    "题目", "题号", "题目标识", "卷种", "来源页", "url", "模块", "章节", "题干", "错误类型", "深层错因",
    "核心诊断", "错因机制指纹", "掌握等级", "重复状态", "高价值题", "复盘次数", "最近报告",
    "date:首次复盘:start", "date:首次复盘:is_datetime",
    "date:最近复盘:start", "date:最近复盘:is_datetime",
]
TABLES = ["数学错题复盘记录", "数学真题错题复盘记录", "数学模拟卷错题复盘记录"]
SCORE_FILE = "真题估分.csv"
SCORE_COLS = ["年份", "卷种", "估分下限", "估分上限", "口径", "批改日期", "依据"]
# >>> SHARED: exam_aliases >>>
MATH_EXAM_ALIASES = {"数一": "数学一", "数二": "数学二", "数三": "数学三"}
EN_EXAM_ALIASES = {
    "en1": "en1", "英语一": "en1", "英一": "en1", "201": "en1",
    "en2": "en2", "英语二": "en2", "英二": "en2", "204": "en2",
}
MATH_MODULE_ALIASES = {
    "高数": "高等数学",
    "微积分": "高等数学",
    "高等数学": "高等数学",
    "线代": "线性代数",
    "线性代数": "线性代数",
    "概率": "概率论与数理统计",
    "概率论": "概率论与数理统计",
    "概率统计": "概率论与数理统计",
    "概率论与数理统计": "概率论与数理统计",
}


def _canon_math_exam(raw: str) -> str:
    val = (raw or "").strip()
    return MATH_EXAM_ALIASES.get(val, val)


def _canon_en_exam(raw: str) -> str:
    val = (raw or "").strip()
    return EN_EXAM_ALIASES.get(val) or EN_EXAM_ALIASES.get(val.lower()) or val


def _canon_math_module(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return "其他数学"
    if val in MATH_MODULE_ALIASES:
        return MATH_MODULE_ALIASES[val]
    if "概率" in val or "统计" in val:
        return "概率论与数理统计"
    if "线" in val:
        return "线性代数"
    if "高" in val or "微积分" in val:
        return "高等数学"
    return val
# <<< SHARED: exam_aliases <<<
EXAM_ALIASES = MATH_EXAM_ALIASES
HEAD = """# 数学错题库（纯本地）

本目录是数学错题的本地权威库：三张 CSV（普通、真题、模拟卷）保存题号、卷种、错因、诊断、掌握状态、复盘次数与日期；`正文/` 保存每道错题的复盘历史与深讲（`错题/`）、独立纯题干（`题干/`）与复盘报告（`报告/`）。
"""


# >>> SHARED: math_body_naming >>>
def canon_ident(ident: str) -> str:
    return (ident or "").replace("\\|", "|").strip()


def legacy_body_name(ident: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", canon_ident(ident).replace("|", "~")).strip() + ".md"


def body_name(ident: str) -> str:
    c = canon_ident(ident)
    stem = re.sub(r'[\\/:*?"<>|]', "_", c.replace("|", "~")).strip()
    h = hashlib.sha256(c.encode("utf-8")).hexdigest()[:8]
    return f"{stem}__{h}.md"


def resolve_existing_body_path(
    folder: Path,
    ident: str,
    all_idents: set[str] | list[str] | None = None,
) -> Path | None:
    hashed = folder / body_name(ident)
    if hashed.is_file():
        return hashed
    old_name = legacy_body_name(ident)
    old = folder / old_name
    if old.is_file():
        if all_idents is not None:
            colliders = {canon_ident(x) for x in all_idents if legacy_body_name(x) == old_name}
            if len(colliders) > 1:
                return None
        return old
    return None
# <<< SHARED: math_body_naming <<<


def key(r):
    return canon_ident(r.get("题目标识") or "") or (r.get("url") or "")


def legacy_report_name(page_id: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", page_id.strip()) + ".md"


def report_name(page_id: str) -> str:
    """Collision-free deterministic report filename derived from page_id."""
    c = page_id.strip()
    stem = re.sub(r'[\\/:*?"<>|]', "_", c)
    h = hashlib.sha256(c.encode("utf-8")).hexdigest()[:8]
    return f"{stem}__{h}.md"


def resolve_existing_report_path(
    folder: Path, page_id: str, all_page_ids: list[str] | set[str] | None = None
) -> tuple[Path | None, bool]:
    """Return (existing_path, is_ambiguous_legacy)."""
    c = page_id.strip()
    hashed = folder / report_name(c)
    if hashed.is_file():
        return hashed, False
    old_name = legacy_report_name(c)
    old = folder / old_name
    if old.is_file():
        if all_page_ids is not None:
            colliders = {x.strip() for x in all_page_ids if legacy_report_name(x) == old_name}
            if len(colliders) > 1:
                return None, True
        return old, False
    return None, False


def _norm_text(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n").rstrip()


def _all_snapshot_idents(snap: dict) -> list[str]:
    return [canon_ident(key(r)) for t in snap.get("tables", []) for r in t.get("rows", []) if key(r)]


@contextmanager
def _store_lock(root: Path, timeout_s: float = 3.0):
    lock_path = root / ".store.lock"
    try:
        with _file_lock(lock_path, timeout=timeout_s):
            yield
    except TimeoutError as exc:
        raise SystemExit(f"无法获取本地错题库写锁：{lock_path}（请确认无其他进程正在写入）") from exc


def norm_exam(raw: str | None) -> str:
    val = (raw or "").strip()
    if val:
        return EXAM_ALIASES.get(val, val)
    loaded = _load_active_profile(strict_explicit=False)
    if loaded:
        prof_math = ((loaded[0].get("exam_profile") or {}).get("math") or "").strip()
        if prof_math:
            return EXAM_ALIASES.get(prof_math, prof_math)
    return "数学"


def _row_exam_norm(r: dict) -> str:
    val = cell(r.get("卷种")).strip()
    if not val:
        return "数学"
    return EXAM_ALIASES.get(val, val)


def norm_row(r: dict) -> dict:
    out = dict(r)
    if out.get("题目标识"):
        out["题目标识"] = key(out)
    # Map manifest date fields to local CSV schema
    if "首次复盘" in out and not out.get("date:首次复盘:start"):
        out["date:首次复盘:start"] = cell(out.pop("首次复盘"))[:10]
        out["date:首次复盘:is_datetime"] = "0"
    elif "首次复盘" in out:
        out.pop("首次复盘", None)
    if "最近复盘" in out and not out.get("date:最近复盘:start"):
        out["date:最近复盘:start"] = cell(out.pop("最近复盘"))[:10]
        out["date:最近复盘:is_datetime"] = "0"
    elif "最近复盘" in out:
        out.pop("最近复盘", None)
    if isinstance(out.get("深层错因"), list):
        out["深层错因"] = "；".join(str(x) for x in out["深层错因"])
    if isinstance(out.get("高价值题"), bool):
        out["高价值题"] = "true" if out["高价值题"] else "false"
    return {k: v for k, v in out.items() if k in COLS}


def load_rows(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    rows = data["results"] if isinstance(data, dict) else data
    for r in rows:
        if not key(r):
            raise SystemExit(f"{path}: 有一行缺少题目标识和 url，无法合并")
    return [norm_row(r) for r in rows]


def cell(v):
    return "" if v is None else str(v)


def _validate_score_args(score_args) -> tuple[str, str, str, str]:
    y, lo, hi, date_str = (str(s).strip() for s in score_args)
    if not re.fullmatch(r"\d{4}", y) or not (1990 <= int(y) <= 2099):
        raise SystemExit(f"错误：年份格式无效：{y!r}（需为 1990–2099 的四位年份）")
    try:
        lo_val = float(lo)
        hi_val = float(hi)
    except ValueError as exc:
        raise SystemExit(f"错误：估分上下限必须为数字（收到 {lo!r}、{hi!r}）") from exc
    if not (math.isfinite(lo_val) and math.isfinite(hi_val)) or not (0 <= lo_val <= hi_val <= 150):
        raise SystemExit("错误：估分需满足有限数值且 0 ≤ 下限 ≤ 上限 ≤ 150")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        raise SystemExit(f"错误：批改日期格式无效：{date_str!r}（需为 YYYY-MM-DD）")
    try:
        date.fromisoformat(date_str)
    except ValueError as exc:
        raise SystemExit(f"错误：批改日期不是有效日历日期：{date_str!r}") from exc
    return y, lo, hi, date_str


def set_score(root: Path, a):
    y, lo, hi, date_str = _validate_score_args(a.score)
    exam = norm_exam(a.exam)
    root.mkdir(parents=True, exist_ok=True)
    path = root / SCORE_FILE
    existing = []
    if path.exists():
        for r in csv.DictReader(path.open(encoding="utf-8-sig", newline="")):
            existing.append({
                "年份": r.get("年份", ""),
                "卷种": r.get("卷种") or "数学",
                "估分下限": r.get("估分下限", ""),
                "估分上限": r.get("估分上限", ""),
                "口径": r.get("口径", ""),
                "批改日期": r.get("批改日期", ""),
                "依据": r.get("依据", ""),
            })
    rows = [r for r in existing if not (r["年份"] == y and r["卷种"] == exam)] + [{
        "年份": y,
        "卷种": exam,
        "估分下限": lo,
        "估分上限": hi,
        "口径": "实分" if a.real else "估分",
        "批改日期": date_str,
        "依据": a.basis or "",
    }]
    buf = io.StringIO()
    w = csv.DictWriter(buf, SCORE_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(sorted(rows, key=lambda r: (r["年份"], r["卷种"])))
    _atomic_write_text(path, buf.getvalue())
    print(f"{y} 年 {exam} {'实分' if a.real else '估分'} {lo}–{hi}（已保存本地）")


def _build_derived_files(root: Path, snap: dict) -> dict[str, str]:
    files = {"记录快照.json": json.dumps(snap, ensure_ascii=False, indent=2) + "\n"}
    all_idents = _all_snapshot_idents(snap)
    index = [HEAD]
    for t in snap.get("tables", []):
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(COLS)
        for r in t.get("rows", []):
            w.writerow([cell(r.get(c)) for c in COLS])
        files[t["name"] + ".csv"] = buf.getvalue()

        def _row_md_line(r: dict) -> str:
            k = key(r)
            b_resolved = resolve_existing_body_path(root / "正文" / "错题", k, all_idents)
            b_link_name = b_resolved.name if b_resolved else body_name(k)
            s_resolved = resolve_existing_body_path(root / "正文" / "题干", k, all_idents)
            s_link_name = s_resolved.name if s_resolved else body_name(k)
            stem_col = f"[题干](<正文/题干/{s_link_name}>)" if (s_resolved is not None or cell(r.get("题干"))) else "-"
            return (
                f"| {cell(r.get('题号'))} | {cell(r.get('卷种')) or '-'} | {cell(r.get('模块'))} | {cell(r.get('章节'))} | "
                f"{cell(r.get('错误类型'))} | {cell(r.get('掌握等级'))} | [复盘](<正文/错题/{b_link_name}>) | {stem_col} |\n"
            )

        index.append(
            f"\n## {t['name']}\n\n共 {len(t.get('rows', []))} 条。[打开表格]({t['name']}.csv)\n\n"
            "| 题号 | 卷种 | 模块 | 章节 | 错误类型 | 掌握等级 | 正文 | 题干 |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n"
            + "".join(_row_md_line(r) for r in t.get("rows", []))
        )
    files["索引.md"] = "".join(index) + "\n"
    return files


def _write_store_snapshot(root: Path, snap: dict) -> dict[str, str]:
    files = _build_derived_files(root, snap)
    root.mkdir(parents=True, exist_ok=True)
    for fn, text in files.items():
        _atomic_write_text(root / fn, text)
    manifest = {
        "files": {fn: hashlib.sha256(text.encode("utf-8")).hexdigest() for fn, text in sorted(files.items())},
        "scope": "local-only",
        "tables": [{"name": t["name"], "records": len(t["rows"])} for t in snap["tables"]],
        "updated_at": _now_iso(),
    }
    _atomic_write_text(root / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return files


def _derived_inconsistencies(root: Path, snap: dict) -> list[str]:
    issues: list[str] = []
    has_tables = bool(snap.get("tables"))
    manifest_path = root / "manifest.json"
    has_csv = any((root / f"{t}.csv").is_file() for t in TABLES)
    if not (has_tables or manifest_path.is_file() or has_csv):
        return issues
    expected = _build_derived_files(root, snap)
    for fn, exp_text in expected.items():
        fpath = root / fn
        if not fpath.is_file():
            issues.append(f"派生文件缺失：{fn}")
            continue
        if fn == "索引.md":
            # 索引.md link targets depend on body files present at snapshot write time;
            # integrity is verified below via manifest.json SHA-256.
            continue
        actual_text = fpath.read_text(encoding="utf-8-sig")
        if actual_text.replace("\r\n", "\n") != exp_text.replace("\r\n", "\n"):
            issues.append(f"派生文件与快照不一致：{fn}")
    if has_tables or manifest_path.is_file():
        if not manifest_path.is_file():
            issues.append("摘要文件缺失：manifest.json")
        else:
            try:
                m_obj = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
                m_files = m_obj.get("files") if isinstance(m_obj, dict) else None
                if not isinstance(m_files, dict):
                    issues.append("摘要文件格式无效：manifest.json")
                else:
                    for fn, exp_hash in sorted(m_files.items()):
                        fpath = root / fn
                        if not fpath.is_file():
                            issues.append(f"manifest.json 引用文件缺失：{fn}")
                        else:
                            act_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
                            if act_hash != exp_hash:
                                issues.append(f"manifest.json 哈希不一致：{fn}")
                    for fn in sorted(expected):
                        if fn not in m_files:
                            issues.append(f"manifest.json 缺少派生文件条目：{fn}")
            except (OSError, json.JSONDecodeError) as exc:
                issues.append(f"manifest.json 无法解析：{exc}")
    return issues


def _normalize_report_ref(ref: str) -> str:
    s = cell(ref).strip()
    if s.startswith("local:"):
        s = s[len("local:"):]
    return s.replace("\\", "/").strip()


def _report_ref_matches_filename(ref: str, filename: str) -> bool:
    norm = _normalize_report_ref(ref)
    if not norm or norm.startswith(("http://", "https://")):
        return False
    return norm == f"正文/报告/{filename}" or norm == filename or Path(norm).name == filename


def check(root: Path, snap: dict, *, ignore_pending: bool = False) -> int:
    bad = 0
    if not ignore_pending and (root / ".manifest-pending.json").exists():
        print("未完成事务：检测到 .manifest-pending.json，上次 manifest 写入可能中断，请用原 manifest 重试恢复")
        bad += 1
    for issue in _derived_inconsistencies(root, snap):
        print(issue)
        bad += 1
    all_idents = _all_snapshot_idents(snap)
    legacy_groups: dict[str, set[str]] = {}
    for ident in all_idents:
        legacy_groups.setdefault(legacy_body_name(ident), set()).add(ident)
    for lname, idents in sorted(legacy_groups.items()):
        if len(idents) <= 1:
            continue
        for sub in ("错题", "题干"):
            legacy_file = root / "正文" / sub / lname
            if not legacy_file.is_file():
                continue
            unmigrated = sorted(i for i in idents if not (root / "正文" / sub / body_name(i)).is_file())
            if unmigrated:
                print(
                    f"命名碰撞：正文/{sub}/{lname} 被多个未迁移题目标识共享（{', '.join(unmigrated)}），"
                    "已保留原文件，请核对后分别写入哈希防撞文件名"
                )
                bad += 1
    for t in snap.get("tables", []):
        for r in t.get("rows", []):
            k = key(r)
            name = body_name(k)
            bpath = resolve_existing_body_path(root / "正文" / "错题", k, all_idents)
            if bpath is None:
                print(f"缺正文：{t['name']} {cell(r.get('题目'))} → 正文/错题/{name}")
                bad += 1
            else:
                btext = bpath.read_text(encoding="utf-8-sig")
                if not btext.strip():
                    print(f"空正文：{t['name']} {cell(r.get('题目'))} → 正文/错题/{bpath.name}")
                    bad += 1
                else:
                    body_dates = re.findall(r"(?m)^### 作答记录｜(\d{4}-\d{2}-\d{2})\b", btext)
                    if body_dates:
                        cnt_raw = cell(r.get("复盘次数")).strip()
                        snap_cnt = int(cnt_raw) if cnt_raw.isdigit() else None
                        if snap_cnt is not None and len(body_dates) > snap_cnt:
                            print(
                                f"正文与快照矛盾：{t['name']} {cell(r.get('题目'))} "
                                f"正文含 {len(body_dates)} 段作答记录，但快照复盘次数为 {snap_cnt}"
                            )
                            bad += 1
                        snap_last = cell(r.get("date:最近复盘:start")).strip()[:10]
                        if snap_last and max(body_dates) > snap_last:
                            print(
                                f"正文与快照矛盾：{t['name']} {cell(r.get('题目'))} "
                                f"正文最新作答日 {max(body_dates)} 晚于快照最近复盘日 {snap_last}"
                            )
                            bad += 1
            spath = resolve_existing_body_path(root / "正文" / "题干", k, all_idents)
            if cell(r.get("题干")):
                if spath is None:
                    print(f"缺题干：{t['name']} {cell(r.get('题目'))} → 正文/题干/{name}")
                    bad += 1
                else:
                    stext = _norm_text(spath.read_text(encoding="utf-8-sig"))
                    exp_stem = _norm_text(cell(r.get("题干")))
                    if not stext:
                        print(f"空题干：{t['name']} {cell(r.get('题目'))} → 正文/题干/{spath.name}")
                        bad += 1
                    elif stext != exp_stem:
                        print(f"题干与快照不一致：{t['name']} {cell(r.get('题目'))} → 正文/题干/{spath.name}")
                        bad += 1
            elif spath is not None and not spath.read_text(encoding="utf-8-sig").strip():
                print(f"空题干：{t['name']} {cell(r.get('题目'))} → 正文/题干/{spath.name}")
                bad += 1
            rep = cell(r.get("最近报告"))
            if rep and not rep.startswith(("http://", "https://")):
                rel_rep = _normalize_report_ref(rep)
                if not (root / rel_rep).exists() and not (root / "正文" / "报告" / Path(rel_rep).name).exists():
                    print(f"缺报告：{rep}")
                    bad += 1
    print("检查通过" if not bad else f"共 {bad} 项需处理")
    return bad


def _norm_cmp_row(raw_props: dict | None, stable: str) -> dict[str, str]:
    n = norm_row(raw_props or {})
    if not n.get("题目标识"):
        n["题目标识"] = canon_ident(stable)
    out: dict[str, str] = {}
    for c in COLS:
        v = n.get(c)
        if c == "高价值题":
            if isinstance(v, bool):
                out[c] = "true" if v else "false"
            else:
                s = cell(v).strip().lower()
                out[c] = "true" if s in {"true", "1", "yes"} else ("false" if s in {"false", "0", "no"} else "")
        elif c == "复盘次数":
            s = cell(v).strip()
            out[c] = str(int(s)) if s.isdigit() else s
        elif c in {"date:首次复盘:start", "date:最近复盘:start"}:
            out[c] = cell(v).strip()[:10]
        elif c == "date:首次复盘:is_datetime":
            out[c] = "0" if out.get("date:首次复盘:start") else ""
        elif c == "date:最近复盘:is_datetime":
            out[c] = "0" if out.get("date:最近复盘:start") else ""
        else:
            out[c] = cell(v).strip()
    return out


def _rows_equal(cur: dict[str, str], target: dict[str, str]) -> tuple[bool, list[str]]:
    diffs: list[str] = []
    for c in COLS:
        if c == "url" and not target.get("url"):
            continue
        if cur.get(c, "") != target.get(c, ""):
            diffs.append(f"{c}({cur.get(c, '')!r} != {target.get(c, '')!r})")
    return (not diffs), diffs


def _row_to_live_props(row: dict) -> dict:
    raw_causes = row.get("深层错因")
    if isinstance(raw_causes, list):
        causes = [str(x).strip() for x in raw_causes if str(x).strip()]
    else:
        causes = [x.strip() for x in re.split(r"[；;]", cell(raw_causes)) if x.strip()]
    raw_cnt = row.get("复盘次数")
    try:
        cnt = int(str(raw_cnt).strip()) if cell(raw_cnt).strip() else 0
    except ValueError:
        cnt = 0
    raw_hv = row.get("高价值题")
    hv = raw_hv if isinstance(raw_hv, bool) else (cell(raw_hv).strip().lower() in {"true", "1", "yes"})
    first_d = cell(row.get("date:首次复盘:start") or row.get("首次复盘")).strip()[:10] or None
    last_d = cell(row.get("date:最近复盘:start") or row.get("最近复盘")).strip()[:10] or None
    props = {
        "题目": cell(row.get("题目")),
        "题目标识": key(row),
        "模块": cell(row.get("模块")),
        "章节": cell(row.get("章节")),
        "题号": cell(row.get("题号")),
        "来源页": cell(row.get("来源页")),
        "错误类型": cell(row.get("错误类型")),
        "深层错因": causes,
        "掌握等级": cell(row.get("掌握等级")),
        "重复状态": cell(row.get("重复状态")) or None,
        "高价值题": hv,
        "首次复盘": first_d,
        "最近复盘": last_d,
        "复盘次数": cnt,
        "核心诊断": cell(row.get("核心诊断")),
        "最近报告": cell(row.get("最近报告")) or None,
        "错因机制指纹": cell(row.get("错因机制指纹")),
    }
    if cell(row.get("卷种")):
        props["卷种"] = cell(row.get("卷种"))
    if cell(row.get("题干")):
        props["题干"] = cell(row.get("题干"))
    return props


def export_live(root: Path, output_path: Path, keys: list[str] | None, summary_ids: list[str] | None) -> None:
    snap_path = root / "记录快照.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
    all_idents = _all_snapshot_idents(snap)
    by_key: dict[str, dict] = {}
    for t in snap.get("tables", []):
        for r in t.get("rows", []):
            k = key(r)
            if k:
                by_key[k] = r
    target_keys = [canon_ident(k) for k in keys if canon_ident(k)] if keys is not None else sorted(by_key)
    rows_out: dict[str, list[dict]] = {}
    for k in target_keys:
        r = by_key.get(k)
        if r is None:
            rows_out[k] = []
            continue
        bpath = resolve_existing_body_path(root / "正文" / "错题", k, all_idents)
        body_text = _norm_text(bpath.read_text(encoding="utf-8-sig")) if bpath else ""
        url = cell(r.get("url")) or cell(r.get("来源页")) or f"local:{body_name(k)}"
        rows_out[k] = [{
            "page_id": f"local:{k}",
            "title": cell(r.get("题目")) or k,
            "url": url,
            "parent_id": "local-math-store",
            "properties": _row_to_live_props(r),
            "body": body_text,
        }]
    pages_out: dict[str, dict] = {}
    clean_sids = [sid.strip() for sid in (summary_ids or []) if sid.strip()]
    for sid_clean in clean_sids:
        rpath, is_ambig = resolve_existing_report_path(root / "正文" / "报告", sid_clean, clean_sids)
        if is_ambig:
            raise SystemExit(
                f"报告旧文件名存在歧义：{legacy_report_name(sid_clean)}（被多个报告 ID 共享），"
                "已保留原文件，请核对后分别迁移到哈希防撞文件名"
            )
        body_text = _norm_text(rpath.read_text(encoding="utf-8-sig")) if rpath is not None else ""
        pages_out[sid_clean] = {
            "page_id": sid_clean,
            "title": sid_clean,
            "url": f"local:正文/报告/{report_name(sid_clean)}",
            "parent_id": "local-math-store",
            "properties": {},
            "body": body_text,
        }
    live = {
        "schema_signature": "local-math-store-v1",
        "database_page_id": "local-math-store",
        "new_row_defaults": {},
        "rows": rows_out,
        "pages": pages_out,
        "readonly_page_ids": [],
    }
    _atomic_write_text(output_path, json.dumps(live, ensure_ascii=False, indent=2) + "\n")
    print(f"EXPORTED LIVE: rows={len(rows_out)} pages={len(pages_out)} path={output_path}")


def _apply_row_and_report_updates(
    snap_in: dict, items: list[dict], existing_loc_keys: dict[str, str], default_table: str
) -> tuple[dict, list[tuple[str, str]]]:
    """Return (updated_snap_copy, list of (old_legacy_report_name, new_hashed_report_name))."""
    snap_out = copy.deepcopy(snap_in)
    tables_out = {t["name"]: t for t in snap_out.get("tables", [])}
    loc_out: dict[str, tuple[str, dict]] = {}
    for tname, t in tables_out.items():
        for r in t.get("rows", []):
            loc_out[key(r)] = (tname, r)
    migrated_reports: list[tuple[str, str]] = []
    for item in items:
        if item["kind"] in {"row", "transfer"}:
            stable = item["stable"]
            row = item["row"]
            tname = existing_loc_keys.get(stable, default_table)
            t = tables_out.setdefault(tname, {"name": tname, "rows": []})
            if stable in loc_out and loc_out[stable][0] == tname:
                target_row = loc_out[stable][1]
                target_row.update({k: v for k, v in row.items() if not (k == "url" and not v)})
            else:
                new_r = dict(row)
                t["rows"].append(new_r)
                loc_out[stable] = (tname, new_r)
        elif item["kind"] == "summary":
            old_rp = item.get("old_report_path")
            new_name = report_name(item["page_id"])
            if old_rp is not None and old_rp.name != new_name:
                migrated_reports.append((old_rp.name, new_name))
    for old_name, new_name in migrated_reports:
        for t in tables_out.values():
            for r in t.get("rows", []):
                if _report_ref_matches_filename(cell(r.get("最近报告")), old_name):
                    r["最近报告"] = f"local:正文/报告/{new_name}"
    snap_out["tables"] = [tables_out[n] for n in TABLES if n in tables_out]
    return snap_out, migrated_reports


def _file_sha256_or_none(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_derived_recovery_hashes(root: Path, pending_obj: dict) -> list[str]:
    bef = pending_obj.get("before_derived_hashes")
    exp = pending_obj.get("expected_derived_hashes")
    if not isinstance(bef, dict) or not isinstance(exp, dict):
        return []
    issues: list[str] = []
    for fn in sorted(set(bef) | set(exp)):
        if fn == "索引.md":
            # 索引.md link names can shift legitimately when legacy body files migrate.
            continue
        cur_h = _file_sha256_or_none(root / fn)
        allowed = {bef.get(fn), exp.get(fn)}
        if cur_h not in allowed:
            issues.append(f"派生文件 {fn} 在中断后出现外部手工修改，已中止并保留现场")
    return issues


def apply_manifest(root: Path, manifest_path: Path, default_table: str) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict):
        raise SystemExit("manifest 格式无效：顶层必须是 JSON 对象")
    if manifest.get("protocol") != "kaoyan-math-write-manifest-v3":
        raise SystemExit(
            f"manifest protocol 不支持：{manifest.get('protocol')!r}（需要 'kaoyan-math-write-manifest-v3'）"
        )
    raw_hash = manifest.get("manifest_hash")
    if not isinstance(raw_hash, str) or not raw_hash.strip():
        raise SystemExit("manifest_hash 校验失败：缺少有效的 manifest_hash")
    content = {k: v for k, v in manifest.items() if k != "manifest_hash"}
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if raw_hash != digest:
        raise SystemExit("manifest_hash 校验失败：manifest 在生成后被篡改")

    with _store_lock(root):
        pending_path = root / ".manifest-pending.json"
        recovering_same = False
        pending_obj: dict = {}
        if pending_path.is_file():
            try:
                pending_obj = json.loads(pending_path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"CONFLICT: 待恢复事务文件损坏（{pending_path}：{exc}），已中止并保留现场。", file=sys.stderr)
                raise SystemExit(2)
            if not isinstance(pending_obj, dict) or pending_obj.get("manifest_hash") != digest:
                bid = pending_obj.get("batch_id", "未知") if isinstance(pending_obj, dict) else "未知"
                print(
                    f"CONFLICT: 存在另一份未完成的 manifest 事务（batch_id={bid}），"
                    "请先用原 manifest 重试恢复，已保留现场。",
                    file=sys.stderr,
                )
                raise SystemExit(2)
            recovering_same = True
            derived_conflicts = _check_derived_recovery_hashes(root, pending_obj)
            if derived_conflicts:
                print("CONFLICT: 检测到中断后派生文件存在外部修改，已中止并保留现场：", file=sys.stderr)
                for msg in derived_conflicts:
                    print(f"  - {msg}", file=sys.stderr)
                raise SystemExit(2)

        snap_path = root / "记录快照.json"
        snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
        snap["scope"] = "local-only"
        tables = {t["name"]: t for t in snap.get("tables", [])}
        all_idents = _all_snapshot_idents(snap)

        existing_loc: dict[str, tuple[str, dict]] = {}
        for tname, t in tables.items():
            for r in t.get("rows", []):
                existing_loc[key(r)] = (tname, r)

        body_dir = root / "正文" / "错题"
        stem_dir = root / "正文" / "题干"
        report_dir = root / "正文" / "报告"

        ops = manifest.get("operations", [])
        batch_sids = [str(op.get("key") or (op.get("expected") or {}).get("page_id") or "summary").strip() for op in ops if op.get("kind") == "summary"]
        report_targets: dict[str, str] = {}
        for sid in batch_sids:
            rname = report_name(sid)
            if rname in report_targets and report_targets[rname] != sid:
                print(f"CONFLICT: 批内报告路径冲突：{report_targets[rname]} 与 {sid} 映射到同一文件 {rname}", file=sys.stderr)
                raise SystemExit(2)
            report_targets[rname] = sid

        # Atomic pre-check of ALL operations before touching any file.
        plans: list[dict] = []
        conflicts: list[str] = []
        for op in ops:
            kind = op.get("kind")
            expected = op.get("expected") or {}
            before = op.get("before")
            if kind in {"row", "transfer"}:
                stable = canon_ident(op.get("stable_key") or key(expected.get("properties") or {}))
                if not stable:
                    raise SystemExit("manifest row/transfer 操作缺少 stable_key")
                exp_props = dict(expected.get("properties") or {})
                exp_cmp = _norm_cmp_row(exp_props, stable)
                exp_row = norm_row(exp_props)
                if not exp_row.get("题目标识"):
                    exp_row["题目标识"] = stable
                exp_body = _norm_text(str(expected.get("body") or ""))
                exp_stem = _norm_text(cell(exp_props.get("题干") or exp_row.get("题干")))

                cur_row_raw = existing_loc[stable][1] if stable in existing_loc else None
                explicit_exams = {"数学一", "数学二", "数学三"}
                if cur_row_raw is not None:
                    old_ex = norm_exam(cur_row_raw.get("卷种")) if cell(cur_row_raw.get("卷种")) else ""
                    new_ex = norm_exam(exp_row.get("卷种")) if cell(exp_row.get("卷种")) else ""
                    if old_ex in explicit_exams and new_ex in explicit_exams and old_ex != new_ex:
                        conflicts.append(f"{stable}（卷种冲突）：本地为 {old_ex}，清单为 {new_ex}；拒绝合并跨卷同号题")
                        continue
                cur_cmp = _norm_cmp_row(cur_row_raw, stable) if cur_row_raw is not None else None
                cur_body_path = resolve_existing_body_path(body_dir, stable, all_idents)
                cur_body = _norm_text(cur_body_path.read_text(encoding="utf-8-sig")) if cur_body_path else None
                cur_stem_path = resolve_existing_body_path(stem_dir, stable, all_idents)
                cur_stem = _norm_text(cur_stem_path.read_text(encoding="utf-8-sig")) if cur_stem_path else None

                # Already applied?
                row_matches_exp = cur_cmp is not None and _rows_equal(cur_cmp, exp_cmp)[0]
                body_matches_exp = cur_body == exp_body
                stem_matches_exp = (not exp_stem) or (cur_stem == exp_stem)
                if row_matches_exp and body_matches_exp and stem_matches_exp:
                    plans.append({"action": "skip", "kind": kind, "stable": stable})
                    continue

                if recovering_same:
                    if before is None:
                        row_ok_rec = (cur_row_raw is None) or row_matches_exp
                        body_ok_rec = (cur_body is None) or body_matches_exp
                        stem_ok_rec = (not exp_stem) or (cur_stem is None) or stem_matches_exp
                    else:
                        bef_props = dict(before.get("properties") or {})
                        bef_cmp = _norm_cmp_row(bef_props, stable)
                        bef_body = _norm_text(str(before.get("body") or ""))
                        bef_stem = _norm_text(cell(bef_props.get("题干")))
                        row_ok_rec = row_matches_exp or (cur_cmp is not None and _rows_equal(cur_cmp, bef_cmp)[0])
                        body_ok_rec = body_matches_exp or (cur_body == bef_body)
                        stem_ok_rec = (not exp_stem) or stem_matches_exp or (cur_stem is None) or (bool(bef_stem) and cur_stem == bef_stem)
                    if row_ok_rec and body_ok_rec and stem_ok_rec:
                        plans.append({
                            "action": "apply", "kind": kind, "stable": stable,
                            "row": exp_row, "body": exp_body, "stem": exp_stem,
                            "old_body_path": cur_body_path, "old_stem_path": cur_stem_path,
                        })
                    else:
                        reasons = []
                        if not row_ok_rec:
                            reasons.append("记录既不匹配基线也不匹配目标（可能已有后续修改）")
                        if not body_ok_rec:
                            reasons.append("正文既不匹配基线也不匹配目标（可能已有手写备注）")
                        if not stem_ok_rec:
                            reasons.append("题干既不匹配基线也不匹配目标")
                        conflicts.append(f"{stable}（恢复冲突，保留当前改动）：" + "；".join(reasons))
                    continue

                # Safe to apply from `before`?
                if before is None:
                    if cur_row_raw is None and cur_body_path is None and (not exp_stem or cur_stem_path is None):
                        plans.append({
                            "action": "apply", "kind": kind, "stable": stable,
                            "row": exp_row, "body": exp_body, "stem": exp_stem,
                            "old_body_path": None, "old_stem_path": None,
                        })
                    else:
                        reasons = []
                        if cur_row_raw is not None:
                            reasons.append(f"当前已存在记录（掌握={cur_cmp.get('掌握等级')}, 次数={cur_cmp.get('复盘次数')}, 最近={cur_cmp.get('date:最近复盘:start')}）")
                        if cur_body_path is not None:
                            reasons.append(f"当前已存在正文文件 {cur_body_path.name}")
                        if exp_stem and cur_stem_path is not None:
                            reasons.append(f"当前已存在题干文件 {cur_stem_path.name}")
                        conflicts.append(f"{stable}（新建冲突）：" + "；".join(reasons))
                else:
                    bef_props = dict(before.get("properties") or {})
                    bef_cmp = _norm_cmp_row(bef_props, stable)
                    bef_body = _norm_text(str(before.get("body") or ""))
                    bef_stem = _norm_text(cell(bef_props.get("题干")))
                    if cur_cmp is None:
                        conflicts.append(f"{stable}（更新冲突）：本地已不存在基线记录")
                        continue
                    row_ok, row_diffs = _rows_equal(cur_cmp, bef_cmp)
                    body_ok = (cur_body == bef_body)
                    stem_ok = (not bef_stem) or (cur_stem is None) or (cur_stem == bef_stem)
                    if row_ok and body_ok and stem_ok:
                        plans.append({
                            "action": "apply", "kind": kind, "stable": stable,
                            "row": exp_row, "body": exp_body, "stem": exp_stem,
                            "old_body_path": cur_body_path, "old_stem_path": cur_stem_path,
                        })
                    else:
                        reasons = []
                        if not row_ok:
                            reasons.append("字段已变：" + ", ".join(row_diffs))
                        if not body_ok:
                            reasons.append("正文与基线不一致（可能已有更新复盘或手写备注）")
                        if not stem_ok:
                            reasons.append("题干与基线不一致")
                        conflicts.append(f"{stable}（冲突，拒绝覆盖）：" + "；".join(reasons))
            elif kind == "summary":
                page_id = str(op.get("key") or expected.get("page_id") or "summary").strip()
                cur_rpath, is_ambig = resolve_existing_report_path(report_dir, page_id, batch_sids)
                if is_ambig:
                    conflicts.append(f"summary:{page_id}（旧文件名歧义）：{legacy_report_name(page_id)} 被多个 ID 共享，已保留原文件")
                    continue
                exp_text = _norm_text(str(expected.get("body") or ""))
                cur_text = _norm_text(cur_rpath.read_text(encoding="utf-8-sig")) if cur_rpath is not None else None
                hashed_rpath = report_dir / report_name(page_id)
                if cur_text == exp_text and hashed_rpath.is_file():
                    plans.append({"action": "skip", "kind": kind, "page_id": page_id})
                    continue
                if recovering_same:
                    if before is None:
                        ok_rec = (cur_text is None) or (cur_text == exp_text)
                    else:
                        bef_text = _norm_text(str(before.get("body") or ""))
                        ok_rec = (cur_text == exp_text) or ((cur_text or "") == bef_text)
                    if ok_rec:
                        plans.append({"action": "apply", "kind": kind, "page_id": page_id, "body": exp_text, "old_report_path": cur_rpath})
                    else:
                        conflicts.append(f"summary:{page_id}（恢复冲突，保留当前改动）：报告正文既不匹配基线也不匹配目标")
                    continue
                if before is None:
                    if cur_text is None:
                        plans.append({"action": "apply", "kind": kind, "page_id": page_id, "body": exp_text, "old_report_path": None})
                    else:
                        conflicts.append(f"summary:{page_id}（新建冲突）：报告文件已存在")
                else:
                    bef_text = _norm_text(str(before.get("body") or ""))
                    if (cur_text or "") == bef_text:
                        plans.append({"action": "apply", "kind": kind, "page_id": page_id, "body": exp_text, "old_report_path": cur_rpath})
                    else:
                        conflicts.append(f"summary:{page_id}（冲突，拒绝覆盖）：报告正文已与基线不一致")

        if conflicts:
            print("CONFLICT: 检测到版本冲突或已有后续修改，已中止并保持本地全部文件原状：", file=sys.stderr)
            for msg in conflicts:
                print(f"  - {msg}", file=sys.stderr)
            raise SystemExit(2)

        existing_loc_keys = {k: v[0] for k, v in existing_loc.items()}
        to_apply = [p for p in plans if p["action"] == "apply"]
        skipped = sum(1 for p in plans if p["action"] == "skip")
        if not to_apply:
            if recovering_same:
                # Re-apply legacy report reference rewrites if any summary migrated before crash
                summary_migrated = [
                    p for p in plans
                    if p.get("kind") == "summary"
                    and any(
                        _report_ref_matches_filename(cell(r.get("最近报告")), legacy_report_name(p["page_id"]))
                        for t in snap.get("tables", [])
                        for r in t.get("rows", [])
                    )
                    and legacy_report_name(p["page_id"]) != report_name(p["page_id"])
                ]
                for p in summary_migrated:
                    old_n = legacy_report_name(p["page_id"])
                    new_n = report_name(p["page_id"])
                    for t in snap.get("tables", []):
                        for r in t.get("rows", []):
                            if _report_ref_matches_filename(cell(r.get("最近报告")), old_n):
                                r["最近报告"] = f"local:正文/报告/{new_n}"
                _write_store_snapshot(root, snap)
                saved_snap = json.loads((root / "记录快照.json").read_text(encoding="utf-8-sig"))
                bad = check(root, saved_snap, ignore_pending=True)
                if bad:
                    raise SystemExit(f"manifest 恢复后自检发现 {bad} 项问题")
                pending_path.unlink(missing_ok=True)
                print(f"MANIFEST RECOVERED: skipped={skipped}")
                return
            bad = check(root, snap)
            if bad:
                raise SystemExit(f"自检发现 {bad} 项不一致（快照/CSV/索引/摘要/正文），未报告保存成功")
            print(f"MANIFEST ALREADY APPLIED: skipped={skipped}")
            return

        target_snap, migrated_reports = _apply_row_and_report_updates(snap, to_apply, existing_loc_keys, default_table)
        if not recovering_same:
            before_derived = _build_derived_files(root, snap)
            expected_derived = _build_derived_files(root, target_snap)
            all_derived_keys = sorted((set(before_derived) | set(expected_derived)) - {"索引.md"})
            before_derived_hashes = {fn: _file_sha256_or_none(root / fn) for fn in all_derived_keys}
            expected_derived_hashes = {
                fn: hashlib.sha256(expected_derived[fn].encode("utf-8")).hexdigest()
                for fn in all_derived_keys
                if fn in expected_derived
            }
            _atomic_write_text(
                pending_path,
                json.dumps(
                    {
                        "manifest_hash": digest,
                        "batch_id": manifest.get("batch_id", ""),
                        "default_table": default_table,
                        "before_derived_hashes": before_derived_hashes,
                        "expected_derived_hashes": expected_derived_hashes,
                    },
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
            )

        written_bodies: list[Path] = []
        written_stems: list[Path] = []
        written_reports: list[Path] = []
        superseded_legacy: list[Path] = []

        for item in to_apply:
            if item["kind"] in {"row", "transfer"}:
                stable = item["stable"]
                bpath = body_dir / body_name(stable)
                _atomic_write_text(bpath, item["body"] + "\n")
                written_bodies.append(bpath)
                old_bp = item.get("old_body_path")
                if old_bp is not None and old_bp.resolve() != bpath.resolve():
                    superseded_legacy.append(old_bp)
                if item["stem"]:
                    spath = stem_dir / body_name(stable)
                    _atomic_write_text(spath, item["stem"] + "\n")
                    written_stems.append(spath)
                    old_sp = item.get("old_stem_path")
                    if old_sp is not None and old_sp.resolve() != spath.resolve():
                        superseded_legacy.append(old_sp)
            elif item["kind"] == "summary":
                rpath = report_dir / report_name(item["page_id"])
                _atomic_write_text(rpath, item["body"] + "\n")
                written_reports.append(rpath)
                old_rp = item.get("old_report_path")
                if old_rp is not None and old_rp.resolve() != rpath.resolve():
                    superseded_legacy.append(old_rp)

        snap = target_snap
        _write_store_snapshot(root, snap)

        for p in written_bodies + written_stems + written_reports:
            if not p.is_file() or p.stat().st_size == 0:
                raise SystemExit(f"落盘读回失败：{p}")
        for old_p in superseded_legacy:
            if old_p.parent == report_dir and any(
                _report_ref_matches_filename(cell(r.get("最近报告")), old_p.name)
                for t in snap.get("tables", [])
                for r in t.get("rows", [])
            ):
                continue
            try:
                old_p.unlink(missing_ok=True)
            except OSError:
                pass
        saved_snap = json.loads((root / "记录快照.json").read_text(encoding="utf-8-sig"))
        bad = check(root, saved_snap, ignore_pending=True)
        if bad:
            raise SystemExit(f"manifest 落盘后自检发现 {bad} 项问题")
        pending_path.unlink(missing_ok=True)
        prefix = "MANIFEST RECOVERED" if recovering_same else "MANIFEST APPLIED"
        print(
            f"{prefix}: rows/transfers={len(written_bodies)} skipped={skipped} "
            f"stems={len(written_stems)} reports={len(written_reports)}"
        )


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="维护纯本地数学错题库（CSV + Markdown + JSON）")
    ap.add_argument("--manifest", help="应用 review_bundle.py 生成的 manifest.json（原子并发校验落盘）")
    ap.add_argument("--export-live", help="从本地错题库导出 review_bundle.py 使用的 live.json")
    ap.add_argument("--keys", help="配合 --export-live 指定逗号分隔的题目标识（缺省导出全部）")
    ap.add_argument("--summary-ids", help="配合 --export-live 指定逗号分隔的报告 ID")
    ap.add_argument("--target-table", choices=TABLES, default="数学错题复盘记录", help="--manifest 新建行的目标表")
    ap.add_argument("--table", action="append", default=[], help="表名=结果文件，可重复")
    ap.add_argument("--replace", action="store_true", help="整表替换本地记录（仅明确要求时）")
    ap.add_argument("--allow-regression", action="store_true", help="允许 --table 合并回退复盘次数或最近复盘日期（仅明确迁移/回滚时）")
    ap.add_argument("--check", action="store_true", help="检查缺失的正文、题干、报告或命名碰撞")
    ap.add_argument("--score", nargs=4, metavar=("年份", "下限", "上限", "批改日期"), help="写入真题整卷估分")
    ap.add_argument("--exam", help="卷种：数学一 / 数学二 / 数学三 / 数学（默认读取 profile.json）")
    ap.add_argument("--basis", help="估分依据，如各题型得分区间")
    ap.add_argument("--real", action="store_true", help="实际得分而非估分")
    ap.add_argument("--store-dir", default=None, help="本地错题库目录")
    a = ap.parse_args()

    root = Path(a.store_dir) if a.store_dir else _resolve_store_dir()
    if a.score:
        _validate_score_args(a.score)
        with _store_lock(root):
            set_score(root, a)
        return
    if a.export_live:
        keys = a.keys.split(",") if a.keys is not None else None
        sids = a.summary_ids.split(",") if a.summary_ids else None
        export_live(root, Path(a.export_live), keys, sids)
        return
    if a.manifest:
        apply_manifest(root, Path(a.manifest), a.target_table)
        return

    if a.check:
        snap_path = root / "记录快照.json"
        snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
        snap["scope"] = "local-only"
        raise SystemExit(1 if check(root, snap) else 0)
    if not a.table:
        raise SystemExit("需要 --manifest、--table、--score 或 --check")

    incoming: dict[str, list[dict]] = {}
    for spec in a.table:
        name, _, path = spec.partition("=")
        if name not in TABLES:
            raise SystemExit(f"未知表：{name}；可选：{', '.join(TABLES)}")
        incoming.setdefault(name, []).extend(load_rows(path))

    with _store_lock(root):
        if (root / ".manifest-pending.json").exists():
            print(
                "CONFLICT: 检测到未完成的 .manifest-pending.json 事务，拒绝执行 --table；请先用原 manifest 恢复。",
                file=sys.stderr,
            )
            raise SystemExit(2)
        snap_path = root / "记录快照.json"
        snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
        snap["scope"] = "local-only"
        tables = {t["name"]: t for t in snap.get("tables", [])}
        explicit_exams = {"数学一", "数学二", "数学三"}

        projected_tables: dict[str, dict[tuple[str, str], str]] = {}
        for tname in TABLES:
            pairs: dict[tuple[str, str], str] = {}
            if not (a.replace and tname in incoming):
                for er in tables.get(tname, {}).get("rows", []):
                    k = key(er)
                    if k:
                        pairs[(_row_exam_norm(er), k)] = cell(er.get("题目")) or k
            for nr in incoming.get(tname, []):
                k = key(nr)
                if k:
                    pairs[(_row_exam_norm(nr), k)] = cell(nr.get("题目")) or k
            projected_tables[tname] = pairs

        cross_dups: list[str] = []
        for name, new in incoming.items():
            seen_pairs: set[tuple[str, str]] = set()
            for r in new:
                pair = (_row_exam_norm(r), key(r))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                for other_name in TABLES:
                    if other_name == name:
                        continue
                    if pair in projected_tables.get(other_name, {}):
                        cross_dups.append(
                            f"{name} {cell(r.get('题目')) or pair[1]}（卷种={pair[0]}，题目标识={pair[1]}）已存在于 {other_name}"
                        )
        if cross_dups:
            print(
                "CONFLICT: 检测到跨表重复题目标识，已整批拒绝并保持原文件不变"
                "（避免周复盘出现重复 uid；请保留在原表或先从原表移除后再迁移）：",
                file=sys.stderr,
            )
            for msg in cross_dups:
                print(f"  - {msg}", file=sys.stderr)
            raise SystemExit(2)

        if not a.replace and not a.allow_regression:
            regressions: list[str] = []
            for name, new in incoming.items():
                existing_rows = {key(r): norm_row(r) for r in tables.get(name, {}).get("rows", [])}
                for r in new:
                    old = existing_rows.get(key(r))
                    if old is None:
                        continue
                    old_cnt_s = cell(old.get("复盘次数")).strip()
                    new_cnt_s = cell(r.get("复盘次数")).strip()
                    old_cnt = int(old_cnt_s) if old_cnt_s.isdigit() else None
                    new_cnt = int(new_cnt_s) if new_cnt_s.isdigit() else None
                    old_last = cell(old.get("date:最近复盘:start")).strip()[:10]
                    new_last = cell(r.get("date:最近复盘:start")).strip()[:10]
                    old_ex = norm_exam(old.get("卷种")) if cell(old.get("卷种")) else ""
                    new_ex = norm_exam(r.get("卷种")) if cell(r.get("卷种")) else ""
                    lbl = f"{name} {cell(r.get('题目')) or key(r)}（{key(r)}）"
                    if old_cnt is not None and (new_cnt is None or new_cnt < old_cnt):
                        regressions.append(f"{lbl}：复盘次数倒退 {old_cnt} -> {new_cnt_s or '空'}")
                    if old_last and (not new_last or new_last < old_last):
                        regressions.append(f"{lbl}：最近复盘日期倒退 {old_last} -> {new_last or '空'}")
                    if old_ex in explicit_exams and new_ex in explicit_exams and old_ex != new_ex:
                        regressions.append(f"{lbl}：卷种冲突 {old_ex} -> {new_ex}")
            if regressions:
                print(
                    "CONFLICT: --table 合并检测到进度回退或卷种冲突，已整批拒绝并保持原文件不变"
                    "（日常更新请走 --manifest；确需人工回滚或迁移请显式传 --allow-regression 或 --replace）：",
                    file=sys.stderr,
                )
                for msg in regressions:
                    print(f"  - {msg}", file=sys.stderr)
                raise SystemExit(2)

        for name, new in incoming.items():
            t = tables.setdefault(name, {"name": name, "rows": []})
            if a.replace:
                t["rows"] = list({key(r): r for r in new}.values())
            else:
                by_key = {key(r): norm_row(r) for r in t["rows"]}
                t["rows"] = list(by_key.values())
                for r in new:
                    old = by_key.get(key(r))
                    if old is None:
                        t["rows"].append(r)
                        by_key[key(r)] = r
                    else:
                        old.update({k: v for k, v in r.items() if not (k == "url" and not v)})
            print(f"{name}: {'替换为' if a.replace else '合并后'} {len(t['rows'])} 条（本次 {len(new)} 条）")

        snap["tables"] = [tables[n] for n in TABLES if n in tables]
        _write_store_snapshot(root, snap)


if __name__ == "__main__":
    main()
