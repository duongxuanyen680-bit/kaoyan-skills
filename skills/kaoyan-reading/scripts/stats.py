#!/usr/bin/env python3
"""Deterministic storage, migration, and statistics for Kaoyan English (en1/en2) review."""

from __future__ import annotations

import argparse
import contextlib
import csv
import ctypes
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


EXAMS = ["en1", "en2", "待确认"]
ERROR_FIELDS = [
    "attempt_id",
    "exam",
    "year",
    "module",
    "unit",
    "variant",
    "item",
    "item_type",
    "root_cause",
    "detail_cause",
    "result",
    "issue_details",
    "lesson",
    "date",
    "redo_status",
    "review_page",
    "error_group",
]
ATTEMPT_FIELDS = [
    "attempt_id",
    "exam",
    "year",
    "module",
    "unit",
    "variant",
    "date",
    "time_minutes",
    "score_actual",
    "score_low",
    "score_high",
    "review_page",
]
PREV_ERROR_FIELDS = [f for f in ERROR_FIELDS if f != "exam"]
PREV_ATTEMPT_FIELDS = [f for f in ATTEMPT_FIELDS if f != "exam"]
LEGACY_FIELDS = [
    "year",
    "text",
    "question",
    "qtype",
    "cause",
    "result",
    "lesson",
    "date",
    "redo_status",
    "review_page",
]

MODULES = ["阅读", "完型", "新题型", "翻译"]
NEW_VARIANTS = ["7选5", "排序", "小标题匹配", "观点匹配", "多项对应", "小标题对应"]
ROOT_CAUSES = ["词义", "定位", "句法", "推理", "选项比较", "表达"]
RESULTS = ["做错", "蒙对", "失分"]
REDO_STATUSES = ["未重做", "重做已对", "重做仍错"]
READING_UNITS = ["Text 1", "Text 2", "Text 3", "Text 4"]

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


def _resolve_data_dir() -> Path:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_READING_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("reading_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
        if explicit_prof:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.reading_dir，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json 或设置 KAOYAN_READING_DATA_DIR。"
            )
    return SKILL_ROOT / "data"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _today_local() -> date:
    loaded = _load_active_profile()
    tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai") if loaded else "Asia/Shanghai"
    tz = _resolve_tz(tz_name) or _resolve_tz("Asia/Shanghai") or timezone(timedelta(hours=8))
    return _utc_now().astimezone(tz).date()


DATA_DIR: Path | None = None
ERRORS_PATH: Path | None = None
ATTEMPTS_PATH: Path | None = None


def _ensure_paths() -> None:
    global DATA_DIR, ERRORS_PATH, ATTEMPTS_PATH
    if DATA_DIR is None:
        DATA_DIR = _resolve_data_dir()
    if ERRORS_PATH is None:
        ERRORS_PATH = DATA_DIR / "errors.csv"
    if ATTEMPTS_PATH is None:
        ATTEMPTS_PATH = DATA_DIR / "attempts.csv"


class DataError(ValueError):
    """Raised when stored or incoming data violates the contract."""


def _header(path: Path) -> list[str] | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return next(csv.reader(handle), None)


def _atomic_write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    _atomic_write_text(path, buf.getvalue(), encoding="utf-8")


def _read_csv(path: Path, expected: list[str]) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != expected:
            raise DataError(
                f"{path.name} 表头不匹配；期望 {','.join(expected)}，实际 {','.join(reader.fieldnames or [])}"
            )
        return [dict(row) for row in reader]


def _clean(raw: dict[str, object], fields: list[str]) -> dict[str, str]:
    return {name: "" if raw.get(name) is None else str(raw.get(name)).strip() for name in fields}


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


def _normalize_exam(value: str, *, context: str) -> str:
    raw = _canon_en_exam(value.strip() or "待确认")
    if raw not in EXAMS:
        raise DataError(f"{context}: exam 必须是 {EXAMS}，收到 {raw!r}")
    return raw


def _positive_item(value: object, *, context: str) -> str:
    raw = "" if value is None else str(value).strip()
    if not re.fullmatch(r"[1-9]\d*", raw):
        raise DataError(f"{context}: item 必须是正整数，收到 {raw!r}")
    return str(int(raw))


def _decimal(value: str, *, name: str, context: str) -> str:
    if value == "":
        return ""
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise DataError(f"{context}: {name} 必须是非负数字或留空") from exc
    if not number.is_finite() or number < 0:
        raise DataError(f"{context}: {name} 必须是非负数字或留空")
    normalized = format(number.normalize(), "f")
    return "0" if normalized == "-0" else normalized


def _valid_date(value: str, *, context: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise DataError(f"{context}: date 必须是 YYYY-MM-DD") from exc
    return value


def _valid_url(value: str, *, context: str) -> str:
    if not value:
        return ""
    if any(ch in value for ch in ("\r", "\n", "\t")):
        raise DataError(f"{context}: review_page 不能包含换行或制表符")
    lower = value.lower()
    if lower.startswith(("javascript:", "data:")):
        raise DataError(f"{context}: review_page 不支持该协议")
    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"}:
        if not parsed.netloc:
            raise DataError(f"{context}: review_page URL 缺少域名")
        return value
    return value


def _valid_module_shape(record: dict[str, str], *, context: str) -> None:
    module, unit, variant = record["module"], record["unit"], record["variant"]
    if module not in MODULES:
        raise DataError(f"{context}: module 必须是 {MODULES}")
    if module == "阅读":
        if unit not in READING_UNITS or variant:
            raise DataError(f"{context}: 阅读 unit 必须是 {READING_UNITS} 且 variant 留空")
    elif module == "完型":
        if unit != "完型" or variant:
            raise DataError(f"{context}: 完型必须使用 unit=完型 且 variant 留空")
    elif module == "新题型":
        if unit != "新题型" or variant not in NEW_VARIANTS:
            raise DataError(f"{context}: 新题型 unit 必须为新题型，variant 必须是 {NEW_VARIANTS}")
    elif module == "翻译" and (unit != "翻译" or variant):
        raise DataError(f"{context}: 翻译必须使用 unit=翻译 且 variant 留空")


def normalize_attempt(raw: dict[str, object], *, context: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise DataError(f"{context}: 记录必须是 JSON 对象")
    required = ["attempt_id", "year", "module", "unit", "date"]
    missing = [name for name in required if name not in raw]
    if missing:
        raise DataError(f"{context}: 缺少字段 {', '.join(missing)}")
    record = _clean(raw, ATTEMPT_FIELDS)
    record["exam"] = _normalize_exam(record["exam"], context=context)
    if not record["attempt_id"] or len(record["attempt_id"]) > 128 or re.search(r"\s", record["attempt_id"]):
        raise DataError(f"{context}: attempt_id 必须为不含空白的 1-128 字符稳定标识")
    if not re.fullmatch(r"\d{4}", record["year"]):
        raise DataError(f"{context}: year 必须是四位年份")
    _valid_module_shape(record, context=context)
    record["date"] = _valid_date(record["date"], context=context)
    record["review_page"] = _valid_url(record["review_page"], context=context)
    for name in ["time_minutes", "score_actual", "score_low", "score_high"]:
        record[name] = _decimal(record[name], name=name, context=context)
    if record["score_low"] and record["score_high"]:
        if Decimal(record["score_low"]) > Decimal(record["score_high"]):
            raise DataError(f"{context}: score_low 不能大于 score_high")
    if record["module"] != "翻译" and (record["score_low"] or record["score_high"]):
        raise DataError(f"{context}: 建议分数区间仅用于翻译尝试")
    return record


def normalize_error(raw: dict[str, object], *, context: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise DataError(f"{context}: 记录必须是 JSON 对象")
    optional = {"exam", "variant", "issue_details", "redo_status", "review_page", "error_group"}
    missing = [name for name in ERROR_FIELDS if name not in raw and name not in optional]
    if missing:
        raise DataError(f"{context}: 缺少字段 {', '.join(missing)}")
    record = _clean(raw, ERROR_FIELDS)
    record["exam"] = _normalize_exam(record["exam"], context=context)
    if not record["attempt_id"]:
        raise DataError(f"{context}: attempt_id 不能为空")
    if not re.fullmatch(r"\d{4}", record["year"]):
        raise DataError(f"{context}: year 必须是四位年份")
    _valid_module_shape(record, context=context)
    record["item"] = _positive_item(record["item"], context=context)
    for name in ["item_type", "root_cause", "detail_cause", "result", "lesson"]:
        if not record[name]:
            raise DataError(f"{context}: {name} 不能为空")
    if record["root_cause"] not in ROOT_CAUSES:
        raise DataError(f"{context}: root_cause 必须是 {ROOT_CAUSES}")
    if record["result"] not in RESULTS:
        raise DataError(f"{context}: result 必须是 {RESULTS}")
    if record["module"] == "翻译":
        if record["result"] != "失分" or not record["issue_details"]:
            raise DataError(f"{context}: 翻译错误必须 result=失分 且 issue_details 非空")
    elif record["result"] not in {"做错", "蒙对"}:
        raise DataError(f"{context}: 客观题 result 只能是做错或蒙对")
    record["date"] = _valid_date(record["date"], context=context)
    record["redo_status"] = record["redo_status"] or "未重做"
    if record["redo_status"] not in REDO_STATUSES:
        raise DataError(f"{context}: redo_status 必须是 {REDO_STATUSES}")
    record["review_page"] = _valid_url(record["review_page"], context=context)
    return record


def error_key(row: dict[str, str]) -> tuple[str, str, str, str, str, str]:
    return row["exam"], row["year"], row["module"], row["unit"], row["variant"], row["item"]


def _error_sort(row: dict[str, str]) -> tuple[int, int, int, str, str, int]:
    exam_index = EXAMS.index(row["exam"]) if row["exam"] in EXAMS else len(EXAMS)
    module_index = MODULES.index(row["module"])
    unit = READING_UNITS.index(row["unit"]) if row["module"] == "阅读" else 0
    return int(row["year"]), exam_index, module_index, str(unit), row["variant"], int(row["item"])


def _assert_unique(rows: list[dict[str, str]], key_fn, *, context: str) -> None:
    seen: set[object] = set()
    duplicates: list[str] = []
    for row in rows:
        key = key_fn(row)
        if key in seen:
            duplicates.append("|".join(key) if isinstance(key, tuple) else str(key))
        seen.add(key)
    if duplicates:
        raise DataError(f"{context}: 存在重复唯一键：{', '.join(duplicates)}")


def _check_store_pair() -> bool:
    """Return True if both CSVs exist, False if neither exists; raise on half-missing store."""
    _ensure_paths()
    has_err = ERRORS_PATH.is_file()
    has_att = ATTEMPTS_PATH.is_file()
    if has_err != has_att:
        missing = "attempts.csv" if has_err else "errors.csv"
        raise DataError(
            f"数据目录不完整（缺少 {missing}）；拒绝自动补建空表，请先从备份恢复缺失文件：{DATA_DIR}"
        )
    return has_err


def ensure_storage() -> tuple[bool, bool]:
    if _check_store_pair():
        return False, False
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _atomic_write(ERRORS_PATH, ERROR_FIELDS, [])
    _atomic_write(ATTEMPTS_PATH, ATTEMPT_FIELDS, [])
    return True, True


def read_attempts() -> list[dict[str, str]]:
    if not _check_store_pair():
        return []
    if _header(ATTEMPTS_PATH) == PREV_ATTEMPT_FIELDS:
        raise DataError("attempts.csv 缺少 exam 列；请先运行 migrate")
    rows = [normalize_attempt(row, context=f"attempts.csv 第{i}行") for i, row in enumerate(_read_csv(ATTEMPTS_PATH, ATTEMPT_FIELDS), 2)]
    _assert_unique(rows, lambda row: row["attempt_id"], context="attempts.csv")
    return rows


def read_errors() -> list[dict[str, str]]:
    if not _check_store_pair():
        return []
    hdr = _header(ERRORS_PATH)
    if hdr in (LEGACY_FIELDS, PREV_ERROR_FIELDS):
        raise DataError("errors.csv 仍是旧版结构；请先运行 migrate")
    rows = [normalize_error(row, context=f"errors.csv 第{i}行") for i, row in enumerate(_read_csv(ERRORS_PATH, ERROR_FIELDS), 2)]
    _assert_unique(rows, error_key, context="errors.csv")
    return rows


def write_attempts(rows: list[dict[str, str]]) -> None:
    _ensure_paths()
    ordered = sorted(rows, key=lambda row: (row["date"], row["exam"], row["attempt_id"]))
    _atomic_write(ATTEMPTS_PATH, ATTEMPT_FIELDS, ordered)


def write_errors(rows: list[dict[str, str]]) -> None:
    _ensure_paths()
    _atomic_write(ERRORS_PATH, ERROR_FIELDS, sorted(rows, key=_error_sort))


def _load_jsonl_with_raw(path: Path, normalizer) -> list[tuple[dict[str, object], dict[str, str]]]:
    if not path.exists():
        raise DataError(f"输入文件不存在：{path}")
    records: list[tuple[dict[str, object], dict[str, str]]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise DataError(f"{path} 第{line_number}行不是有效 JSON：{exc.msg}") from exc
            records.append((raw, normalizer(raw, context=f"{path} 第{line_number}行")))
    if not records:
        raise DataError("输入 JSONL 没有记录")
    return records


def _load_jsonl(path: Path, normalizer) -> list[dict[str, str]]:
    return [row for _, row in _load_jsonl_with_raw(path, normalizer)]


def _backup(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = path.with_name(f"{path.name}.pre-migration-{stamp}.bak")
    shutil.copy2(path, target)
    return target


def _legacy_attempt_id(row: dict[str, str]) -> str:
    text = row["text"].lower().replace(" ", "-")
    return f"legacy-{row['year']}-{text}-{row['date']}"


def cmd_init(_: argparse.Namespace) -> None:
    _check_store_pair()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        created_errors, created_attempts = ensure_storage()
    states = [
        f"errors.csv {'已创建' if created_errors else '已存在'}",
        f"attempts.csv {'已创建' if created_attempts else '已存在'}",
    ]
    print("；".join(states) + f"：{DATA_DIR}")


def cmd_migrate(_: argparse.Namespace) -> None:
    _ensure_paths()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        has_err = ERRORS_PATH.is_file()
        has_att = ATTEMPTS_PATH.is_file()
        if not has_err and not has_att:
            ensure_storage()
            print("无需迁移：数据已经是新版结构")
            return
        if not has_err and has_att:
            raise DataError(f"数据目录不完整（缺少 errors.csv）；拒绝迁移：{DATA_DIR}")
        err_header = _header(ERRORS_PATH)
        att_header = _header(ATTEMPTS_PATH) if has_att else None
        if has_err and not has_att and err_header != LEGACY_FIELDS:
            raise DataError(f"数据目录不完整（缺少 attempts.csv）；拒绝迁移：{DATA_DIR}")

        if err_header == ERROR_FIELDS and att_header == ATTEMPT_FIELDS:
            read_errors()
            read_attempts()
            print("无需迁移：数据已经是新版结构")
            return

        backups: list[str] = []
        migrated_attempts: list[dict[str, str]] = []
        if att_header is None:
            migrated_attempts = []
        elif att_header == ATTEMPT_FIELDS:
            migrated_attempts = [
                normalize_attempt(row, context=f"attempts.csv 第{i}行")
                for i, row in enumerate(_read_csv(ATTEMPTS_PATH, ATTEMPT_FIELDS), 2)
            ]
        elif att_header == PREV_ATTEMPT_FIELDS:
            backups.append(str(_backup(ATTEMPTS_PATH)))
            prev_att = _read_csv(ATTEMPTS_PATH, PREV_ATTEMPT_FIELDS)
            migrated_attempts = [
                normalize_attempt({**row, "exam": "待确认"}, context=f"旧 attempts.csv 第{i}行")
                for i, row in enumerate(prev_att, 2)
            ]
        else:
            raise DataError(f"无法迁移未知 attempts.csv 表头：{att_header}")

        attempts_by_id = {row["attempt_id"]: row for row in migrated_attempts}
        errors: list[dict[str, str]] = []

        if err_header == ERROR_FIELDS:
            errors = [
                normalize_error(row, context=f"errors.csv 第{i}行")
                for i, row in enumerate(_read_csv(ERRORS_PATH, ERROR_FIELDS), 2)
            ]
        elif err_header == PREV_ERROR_FIELDS:
            backups.append(str(_backup(ERRORS_PATH)))
            prev_err = _read_csv(ERRORS_PATH, PREV_ERROR_FIELDS)
            for i, raw in enumerate(prev_err, 2):
                errors.append(normalize_error({**raw, "exam": "待确认"}, context=f"旧 errors.csv 第{i}行"))
        elif err_header == LEGACY_FIELDS:
            backups.append(str(_backup(ERRORS_PATH)))
            legacy = _read_csv(ERRORS_PATH, LEGACY_FIELDS)
            for index, raw in enumerate(legacy, 2):
                context = f"旧 errors.csv 第{index}行"
                if raw["text"] not in READING_UNITS:
                    raise DataError(f"{context}: text 必须是 {READING_UNITS}")
                if raw["cause"] not in ROOT_CAUSES[:-1]:
                    raise DataError(f"{context}: cause 无法迁移：{raw['cause']!r}")
                attempt_id = _legacy_attempt_id(raw)
                attempts_by_id.setdefault(
                    attempt_id,
                    normalize_attempt(
                        {
                            "attempt_id": attempt_id,
                            "exam": "待确认",
                            "year": raw["year"],
                            "module": "阅读",
                            "unit": raw["text"],
                            "variant": "",
                            "date": raw["date"],
                            "time_minutes": "",
                            "score_actual": "",
                            "score_low": "",
                            "score_high": "",
                            "review_page": raw["review_page"],
                        },
                        context=context,
                    ),
                )
                errors.append(
                    normalize_error(
                        {
                            "attempt_id": attempt_id,
                            "exam": "待确认",
                            "year": raw["year"],
                            "module": "阅读",
                            "unit": raw["text"],
                            "variant": "",
                            "item": raw["question"],
                            "item_type": raw["qtype"],
                            "root_cause": raw["cause"],
                            "detail_cause": raw["qtype"],
                            "result": raw["result"],
                            "issue_details": "",
                            "lesson": raw["lesson"],
                            "date": raw["date"],
                            "redo_status": raw["redo_status"],
                            "review_page": raw["review_page"],
                            "error_group": "",
                        },
                        context=context,
                    )
                )
        else:
            raise DataError(f"无法迁移未知 errors.csv 表头：{err_header}")

        _assert_unique(errors, error_key, context="迁移结果")
        _assert_unique(list(attempts_by_id.values()), lambda row: row["attempt_id"], context="迁移尝试结果")
        write_attempts(list(attempts_by_id.values()))
        write_errors(errors)
    backup_note = "；备份 " + "、".join(backups) if backups else ""
    print(f"迁移完成：错误 {len(errors)} 条，尝试 {len(attempts_by_id)} 条（旧行 exam 标为 待确认）{backup_note}")


ATTEMPT_LINK_FIELDS = ("exam", "year", "module", "unit", "variant")


def _attempt_error_mismatches(err: dict[str, str], att: dict[str, str]) -> list[str]:
    return [
        f"{field}(error={err[field]!r} vs attempt={att[field]!r})"
        for field in ATTEMPT_LINK_FIELDS
        if err[field] != att[field]
    ]


def cmd_validate(_: argparse.Namespace) -> None:
    if not _check_store_pair():
        print(f"EMPTY: {DATA_DIR} 尚未初始化（未找到 errors.csv 与 attempts.csv，只读检查未创建文件）")
        return
    attempts = read_attempts()
    errors = read_errors()
    attempts_by_id = {row["attempt_id"]: row for row in attempts}
    missing = sorted({row["attempt_id"] for row in errors} - set(attempts_by_id))
    if missing:
        raise DataError(f"errors.csv 引用了不存在的 attempt_id：{', '.join(missing)}")
    mismatches: list[str] = []
    for err in errors:
        att = attempts_by_id[err["attempt_id"]]
        diffs = _attempt_error_mismatches(err, att)
        if diffs:
            mismatches.append(f"{'|'.join(error_key(err))} -> {err['attempt_id']}: {', '.join(diffs)}")
    if mismatches:
        raise DataError("errors.csv 与 attempts.csv 关联字段不一致：" + "；".join(mismatches))
    print(f"VALID: {ERRORS_PATH} {len(errors)} 条；{ATTEMPTS_PATH} {len(attempts)} 条；唯一键和引用完整")


def _upsert(existing: list[dict[str, str]], incoming: list[dict[str, str]], key_fn) -> tuple[list[dict[str, str]], int, int, int]:
    by_key = {key_fn(row): row for row in existing}
    added = updated = unchanged = 0
    for row in incoming:
        key = key_fn(row)
        if key not in by_key:
            by_key[key] = row
            added += 1
        elif by_key[key] == row:
            unchanged += 1
        else:
            by_key[key] = row
            updated += 1
    return list(by_key.values()), added, updated, unchanged


def cmd_upsert_attempt(args: argparse.Namespace) -> None:
    incoming = _load_jsonl(Path(args.input), normalize_attempt)
    _assert_unique(incoming, lambda row: row["attempt_id"], context="输入 JSONL")
    _check_store_pair()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        ensure_storage()
        errors_by_attempt: dict[str, list[dict[str, str]]] = {}
        for err in read_errors():
            errors_by_attempt.setdefault(err["attempt_id"], []).append(err)
        for row in incoming:
            linked = errors_by_attempt.get(row["attempt_id"])
            if not linked:
                continue
            diffs = sorted({d for err in linked for d in _attempt_error_mismatches(err, row)})
            if diffs:
                raise DataError(
                    f"attempt {row['attempt_id']} 已被 {len(linked)} 条错题引用，禁止单边修改关联字段："
                    f"{', '.join(diffs)}（如需跨卷或元数据迁移，请先同步处理引用错题）"
                )
        rows, added, updated, unchanged = _upsert(read_attempts(), incoming, lambda row: row["attempt_id"])
        write_attempts(rows)
    print(f"attempt upsert：新增 {added}，更新 {updated}，未变化 {unchanged}；总计 {len(rows)}")


def cmd_upsert(args: argparse.Namespace) -> None:
    pairs = _load_jsonl_with_raw(Path(args.input), normalize_error)
    incoming = [row for _, row in pairs]
    _assert_unique(incoming, error_key, context="输入 JSONL")
    _check_store_pair()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        ensure_storage()
        attempts_by_id = {row["attempt_id"]: row for row in read_attempts()}
        missing = sorted({row["attempt_id"] for row in incoming} - set(attempts_by_id))
        if missing:
            raise DataError(f"请先写入对应 attempt：{', '.join(missing)}")
        for row in incoming:
            att = attempts_by_id[row["attempt_id"]]
            diffs = _attempt_error_mismatches(row, att)
            if diffs:
                raise DataError(f"error {error_key(row)} 与 attempt {att['attempt_id']} 关联字段不一致：{', '.join(diffs)}")
        existing_errors = read_errors()
        existing_by_key = {error_key(row): row for row in existing_errors}
        merged_incoming: list[dict[str, str]] = []
        preserved_redo = 0
        for raw, row in pairs:
            old = existing_by_key.get(error_key(row))
            if old is not None:
                if row["attempt_id"] == old["attempt_id"]:
                    if old["redo_status"] in {"重做已对", "重做仍错"}:
                        explicit_redo = str(raw.get("redo_status") or "").strip() if isinstance(raw, dict) else ""
                        if not explicit_redo or explicit_redo == "未重做":
                            row = dict(row)
                            row["redo_status"] = old["redo_status"]
                            preserved_redo += 1
                else:
                    new_d = row["date"]
                    old_d = old["date"]
                    new_att_d = attempts_by_id[row["attempt_id"]]["date"]
                    old_att_d = attempts_by_id.get(old["attempt_id"], {}).get("date", "")
                    if new_d < old_d or (old_att_d and new_att_d < old_att_d):
                        raise DataError(
                            f"error {'|'.join(error_key(row))}: 拒绝用较早作答 {row['attempt_id']}（{new_d}）"
                            f"覆盖较新诊断 {old['attempt_id']}（{old_d}）"
                        )
                    if new_d == old_d or (old_att_d and new_att_d == old_att_d):
                        raise DataError(
                            f"error {'|'.join(error_key(row))}: 同日存在不同作答 {old['attempt_id']} 与 "
                            f"{row['attempt_id']}（{new_d}），时序不明已中止"
                        )
            merged_incoming.append(row)
        rows, added, updated, unchanged = _upsert(existing_errors, merged_incoming, error_key)
        write_errors(rows)
    extra = f"（保留既有重做状态 {preserved_redo} 条）" if preserved_redo else ""
    print(f"error upsert：新增 {added}，更新 {updated}，未变化 {unchanged}；总计 {len(rows)}{extra}")


def _target_from_args(args: argparse.Namespace) -> tuple[str | None, str, str, str, str, str]:
    exam = _normalize_exam(args.exam, context="update-redo") if args.exam else None
    legacy = args.text is not None or args.question is not None
    if legacy:
        if args.text is None or args.question is None:
            raise DataError("旧阅读调用必须同时提供 --text 和 --question")
        if any(value is not None for value in [args.module, args.unit, args.item]) or args.variant:
            raise DataError("不能混用旧版与新版定位参数")
        return exam, str(args.year), "阅读", args.text, "", str(args.question)
    if args.module is None or args.unit is None or args.item is None:
        raise DataError("新版调用必须提供 --module、--unit 和 --item")
    return exam, str(args.year), args.module, args.unit, args.variant or "", str(args.item)


def cmd_update_redo(args: argparse.Namespace) -> None:
    exam, year, module, unit, variant, item = _target_from_args(args)
    if not _check_store_pair():
        desc = "|".join([exam or "*", year, module, unit, variant, item])
        raise DataError(f"目标记录数量应为 1，实际 0（尚未初始化数据）：{desc}")
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        rows = read_errors()
        if exam is not None:
            target = (exam, year, module, unit, variant, item)
            matches = [row for row in rows if error_key(row) == target]
        else:
            tail = (year, module, unit, variant, item)
            matches = [row for row in rows if error_key(row)[1:] == tail]
            if len(matches) > 1:
                exams = sorted({row["exam"] for row in matches})
                raise DataError(f"命中多卷同题记录（{', '.join(exams)}），请显式传入 --exam")
        if len(matches) != 1:
            desc = "|".join([exam or "*", year, module, unit, variant, item])
            raise DataError(f"目标记录数量应为 1，实际 {len(matches)}：{desc}")
        old = matches[0]["redo_status"]
        matches[0]["redo_status"] = args.status
        write_errors(rows)
    print(f"{'|'.join(error_key(matches[0]))}：{old} -> {args.status}")


def _filter_rows(rows: list[dict[str, str]], module: str | None, exam: str | None) -> list[dict[str, str]]:
    out = rows if module is None else [row for row in rows if row["module"] == module]
    if exam is not None:
        norm_exam = _normalize_exam(exam, context="filter")
        out = [row for row in out if row["exam"] == norm_exam]
    return out


def _unit_key(row: dict[str, str]) -> tuple[str, str, str, str, str]:
    return row["exam"], row["year"], row["module"], row["unit"], row["variant"]


def _unit_name(key: tuple[str, str, str, str, str]) -> str:
    exam, year, module, unit, variant = key
    prefix = {"en1": "英一 ", "en2": "英二 "}.get(exam, "")
    if module == "阅读":
        return f"{prefix}{year} {unit}"
    if module == "新题型":
        return f"{prefix}{year} 新题型（{variant}）"
    return f"{prefix}{year} {module}"


def _distribution(rows: list[dict[str, str]], field: str) -> str:
    counts = Counter(row[field] for row in rows)
    order = ROOT_CAUSES if field == "root_cause" else sorted(counts)
    return "、".join(f"{name}×{counts[name]}" for name in order if counts[name]) or "无"


def _event_id(row: dict[str, str]) -> str:
    if row["module"] == "新题型" and row["error_group"]:
        return f"group:{row['error_group']}"
    return f"item:{row['item']}"


def _problem_score(rows: list[dict[str, str]]) -> float:
    events: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        events.setdefault(_event_id(row), []).append(row)
    score = 0.0
    for event_rows in events.values():
        score += max(0.5 if row["result"] == "蒙对" else 1.0 for row in event_rows)
        if any(row["redo_status"] == "重做仍错" for row in event_rows):
            score += 1.0
    return score


def _group_units(rows: list[dict[str, str]]) -> dict[tuple[str, str, str, str, str], list[dict[str, str]]]:
    grouped: dict[tuple[str, str, str, str, str], list[dict[str, str]]] = {}
    for row in rows:
        grouped.setdefault(_unit_key(row), []).append(row)
    return grouped


def cmd_compare(args: argparse.Namespace) -> None:
    grouped = _group_units(_filter_rows(read_errors(), args.module, args.exam))
    ordered = sorted(grouped.items(), key=lambda pair: (max(row["date"] for row in pair[1]), pair[0]))
    if not ordered:
        print("暂无匹配的问题记录")
        return
    for key, rows in ordered[-args.count:]:
        events = len({_event_id(row) for row in rows})
        print(f"{_unit_name(key)}: 明细 {len(rows)}，问题事件 {events}（{_distribution(rows, 'root_cause')}）")
        for row in sorted(rows, key=lambda value: int(value["item"])):
            print(f"  - 第{row['item']}项 [{row['root_cause']}/{row['detail_cause']}] {row['lesson']}")


def _translation_score_summary(attempts: list[dict[str, str]]) -> str | None:
    ranges = [row for row in attempts if row["module"] == "翻译" and row["score_low"] and row["score_high"]]
    if not ranges:
        return None
    lows = sum(Decimal(row["score_low"]) for row in ranges) / len(ranges)
    highs = sum(Decimal(row["score_high"]) for row in ranges) / len(ranges)
    return f"翻译建议分区间 {len(ranges)} 次，平均 {format(lows, '.2f')}–{format(highs, '.2f')}"


def cmd_stats(args: argparse.Namespace) -> None:
    errors = _filter_rows(read_errors(), args.module, args.exam)
    attempts = _filter_rows(read_attempts(), args.module, args.exam)
    if args.week:
        today = _today_local()
        monday = today - timedelta(days=today.weekday())
        last_monday = monday - timedelta(days=7)
        for label, start, end in [("本周", monday, None), ("上周", last_monday, monday)]:
            selected = [row for row in errors if date.fromisoformat(row["date"]) >= start and (end is None or date.fromisoformat(row["date"]) < end)]
            events = len({_unit_key(row) + (_event_id(row),) for row in selected})
            print(f"{label} {len(selected)} 条，问题事件 {events}：{_distribution(selected, 'root_cause')}")
        return
    events = len({_unit_key(row) + (_event_id(row),) for row in errors})
    print(f"尝试 {len(attempts)} 次；问题明细 {len(errors)} 条；问题事件 {events}：{_distribution(errors, 'root_cause')}")
    module_counts = Counter(row["module"] for row in attempts)
    print("模块尝试：" + "、".join(f"{module}×{module_counts[module]}" for module in MODULES if module_counts[module]) if module_counts else "模块尝试：无")
    score_line = _translation_score_summary(attempts)
    if score_line:
        print(score_line)


def cmd_worst(args: argparse.Namespace) -> None:
    grouped = _group_units(_filter_rows(read_errors(), args.module, args.exam))
    ranked = sorted(grouped.items(), key=lambda pair: (-_problem_score(pair[1]), -max(date.fromisoformat(row["date"]).toordinal() for row in pair[1]), pair[0]))
    if not ranked:
        print("暂无匹配的问题记录")
        return
    for key, rows in ranked[:args.top]:
        print(f"{_unit_name(key)}: 问题分 {_problem_score(rows):.1f}（{_distribution(rows, 'root_cause')}）")


def cmd_trend(args: argparse.Namespace) -> None:
    errors = _filter_rows(read_errors(), args.module, args.exam)
    if args.module:
        years = sorted({row["year"] for row in errors}, key=int)
        details = sorted({row["detail_cause"] for row in errors})
        print("年份\t" + "\t".join(details) + "\t合计")
        for year in years:
            counts = Counter(row["detail_cause"] for row in errors if row["year"] == year)
            print(year + "\t" + "\t".join(str(counts[name]) for name in details) + f"\t{sum(counts.values())}")
        return
    print("模块\t" + "\t".join(ROOT_CAUSES) + "\t合计")
    for module in MODULES:
        counts = Counter(row["root_cause"] for row in errors if row["module"] == module)
        if counts:
            print(module + "\t" + "\t".join(str(counts[name]) for name in ROOT_CAUSES) + f"\t{sum(counts.values())}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="考研英语（英一/英二）综合复盘数据与统计工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="创建新版 errors.csv 与 attempts.csv").set_defaults(func=cmd_init)
    sub.add_parser("migrate", help="幂等迁移旧表（含补齐 exam 列），并先创建备份").set_defaults(func=cmd_migrate)
    sub.add_parser("validate", help="校验两个 CSV、唯一键和引用").set_defaults(func=cmd_validate)

    upsert = sub.add_parser("upsert", help="写入已确认的问题明细 JSONL")
    upsert.add_argument("--input", required=True)
    upsert.set_defaults(func=cmd_upsert)
    upsert_attempt = sub.add_parser("upsert-attempt", help="写入尝试级汇总 JSONL")
    upsert_attempt.add_argument("--input", required=True)
    upsert_attempt.set_defaults(func=cmd_upsert_attempt)

    redo = sub.add_parser("update-redo", help="更新单项重做状态")
    redo.add_argument("--exam", choices=EXAMS, help="卷种：en1 / en2 / 待确认（多卷同题时必填）")
    redo.add_argument("--year", required=True)
    redo.add_argument("--module", choices=MODULES)
    redo.add_argument("--unit")
    redo.add_argument("--variant", default="")
    redo.add_argument("--item", type=int)
    redo.add_argument("--text", choices=READING_UNITS, help="旧阅读兼容参数")
    redo.add_argument("--question", type=int, help="旧阅读兼容参数")
    redo.add_argument("--status", required=True, choices=REDO_STATUSES)
    redo.set_defaults(func=cmd_update_redo)

    for name, function, count_name, default, help_text in [
        ("compare", cmd_compare, "count", 2, "对比最近若干复盘单元"),
        ("worst", cmd_worst, "top", 2, "筛选问题分最高的复盘单元"),
    ]:
        command = sub.add_parser(name, help=help_text)
        command.add_argument(f"--{count_name}", type=int, default=default)
        command.add_argument("--module", choices=MODULES)
        command.add_argument("--exam", choices=EXAMS)
        command.set_defaults(func=function)

    stats = sub.add_parser("stats", help="输出全量或周统计")
    stats.add_argument("--week", action="store_true")
    stats.add_argument("--module", choices=MODULES)
    stats.add_argument("--exam", choices=EXAMS)
    stats.set_defaults(func=cmd_stats)
    trend = sub.add_parser("trend", help="跨模块根因或模块内细因趋势")
    trend.add_argument("--module", choices=MODULES)
    trend.add_argument("--exam", choices=EXAMS)
    trend.set_defaults(func=cmd_trend)
    return parser


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    if getattr(args, "count", 1) <= 0 or getattr(args, "top", 1) <= 0:
        parser.error("--count 和 --top 必须大于 0")
    try:
        _ensure_paths()
        args.func(args)
    except (DataError, OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
