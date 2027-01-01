#!/usr/bin/env python3
"""Deterministic scheduler for the kaoyan-vocab skill.

Language generation belongs to the agent. This script owns CSV integrity,
selection, grading, scheduling, and stats.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import ctypes
import hashlib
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
from pathlib import Path
from typing import Any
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


def _resolve_data_dir() -> Path:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_VOCAB_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("vocab_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
        if explicit_prof:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.vocab_dir，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json 或设置 KAOYAN_VOCAB_DATA_DIR。"
            )
    return SKILL_ROOT / "data"


def _default_batch_size() -> int:
    loaded = _load_active_profile()
    if loaded:
        val = (loaded[0].get("defaults") or {}).get("vocab_batch_size")
        if isinstance(val, int) and val > 0:
            return val
    return 0


DATA_DIR: Path | None = None
VOCAB_PATH: Path | None = None
LOG_PATH: Path | None = None


def _ensure_paths() -> None:
    global DATA_DIR, VOCAB_PATH, LOG_PATH
    if DATA_DIR is None:
        DATA_DIR = _resolve_data_dir()
    if VOCAB_PATH is None:
        VOCAB_PATH = DATA_DIR / "vocab.csv"
    if LOG_PATH is None:
        LOG_PATH = DATA_DIR / "review_log.csv"

VOCAB_FIELDS = [
    "word",
    "meaning",
    "pos",
    "level",
    "error_types",
    "source",
    "mnemonic",
    "example",
    "next_review",
    "review_count",
    "added_date",
    "updated_date",
]

LOG_FIELDS = [
    "timestamp",
    "session_id",
    "word",
    "quiz_type",
    "phase",
    "result",
    "user_answer",
    "expected",
    "error_type",
]

LEVELS = ["新词", "模糊", "基本掌握", "已熟练"]
LEVEL_PRIORITY = {name: i for i, name in enumerate(LEVELS)}
ERROR_TYPES = ["形近词", "义近混淆", "一词多义", "熟词僻义", "搭配", "发音"]
QUIZ_TYPES = ["meaning", "context", "collocation", "contrast"]
PHASES = ["first", "repair"]
RESULTS = ["mastered", "uncertain", "missed"]
RESULT_ALIASES = {"correct": "mastered", "wrong": "missed"}

# These intervals only schedule the difficult-word bank. They do not replace a
# vocabulary app's full spaced-repetition plan.
CORRECT_INTERVALS = {
    "新词": 1,
    "模糊": 2,
    "基本掌握": 4,
    "已熟练": 9,
}
WRONG_INTERVAL_DAYS = 1


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def now_dt() -> datetime:
    loaded = _load_active_profile()
    if loaded:
        tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai")
        tz = _resolve_tz(tz_name)
        if tz is not None:
            return _utc_now().astimezone(tz)
    return _utc_now().astimezone()


def today() -> date:
    return now_dt().date()


def now_iso() -> str:
    return now_dt().replace(tzinfo=None, microsecond=0).isoformat()


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _assert_store_pair_intact(*, allow_uninitialized: bool) -> bool:
    """Return True if both vocab.csv and review_log.csv exist; raise if half-missing."""
    _ensure_paths()
    if (DATA_DIR / ".grade-pending").exists():
        raise ValueError("评分事务未完成；停止其他写入，先运行 recover-grade 核对恢复")
    has_vocab = VOCAB_PATH.is_file()
    has_log = LOG_PATH.is_file()
    if has_vocab != has_log:
        missing = "review_log.csv" if has_vocab else "vocab.csv"
        raise ValueError(
            f"检测到词表与日志不完整（缺少 {missing}）；禁止自动补建空文件以免破坏会话去重保护，请先从备份恢复缺失文件"
        )
    if not has_vocab and not allow_uninitialized:
        raise ValueError("缺少词库与日志（vocab.csv / review_log.csv），请先完成首次 init")
    return has_vocab


def ensure_data_files() -> None:
    if _assert_store_pair_intact(allow_uninitialized=True):
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(VOCAB_PATH, VOCAB_FIELDS, [])
    write_csv(LOG_PATH, LOG_FIELDS, [])


def _verify_csv_header(path: Path, expected: list[str]) -> None:
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        actual = next(csv.reader(handle), [])
    if actual != expected:
        raise ValueError(
            f"{path.name} 表头不匹配；期望 {','.join(expected)}，实际 {','.join(actual)}"
        )


def read_csv(path: Path, fields: list[str]) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows: list[dict[str, str]] = []
        for row in reader:
            rows.append({field: (row.get(field) or "").strip() for field in fields})
        return rows


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: row.get(field, "") for field in fields})
    _atomic_write_text(path, buf.getvalue(), encoding="utf-8")


def load_vocab() -> list[dict[str, str]]:
    if not _assert_store_pair_intact(allow_uninitialized=True):
        return []
    return read_csv(VOCAB_PATH, VOCAB_FIELDS)


def save_vocab(rows: list[dict[str, str]]) -> None:
    _ensure_paths()
    write_csv(VOCAB_PATH, VOCAB_FIELDS, rows)


def load_log() -> list[dict[str, str]]:
    if not _assert_store_pair_intact(allow_uninitialized=True):
        return []
    return [normalize_log_row(row) for row in read_csv(LOG_PATH, LOG_FIELDS)]


def infer_phase(quiz_type: str) -> str:
    value = (quiz_type or "").lower()
    return "repair" if any(token in value for token in ["回炉", "复习", "重测", "二次", "retest", "repair"]) else "first"


def normalize_quiz_type(quiz_type: str) -> str:
    value = (quiz_type or "").strip().lower()
    if value in QUIZ_TYPES:
        return value
    if any(token in value for token in ["搭配", "collocation"]):
        return "collocation"
    if any(token in value for token in ["形近", "义近", "辨析", "contrast"]):
        return "contrast"
    if any(token in value for token in ["语境", "context", "熟词僻义", "一词多义", "polysemy"]):
        return "context"
    return "meaning"


def canonical_result(result: str) -> str:
    value = (result or "").strip().lower()
    return RESULT_ALIASES.get(value, value)


def normalize_log_row(row: dict[str, str]) -> dict[str, str]:
    timestamp = (row.get("timestamp") or "").strip()
    raw_quiz_type = (row.get("quiz_type") or "").strip()
    session_id = (row.get("session_id") or "").strip()
    if not session_id:
        session_id = f"{timestamp[:10] or 'legacy'}-legacy"
    phase = (row.get("phase") or "").strip().lower()
    if phase not in PHASES:
        phase = infer_phase(raw_quiz_type)
    return {
        "timestamp": timestamp,
        "session_id": session_id,
        "word": (row.get("word") or "").strip(),
        "quiz_type": normalize_quiz_type(raw_quiz_type),
        "phase": phase,
        "result": canonical_result(row.get("result") or ""),
        "user_answer": (row.get("user_answer") or "").strip(),
        "expected": (row.get("expected") or "").strip(),
        "error_type": normalize_error_types(row.get("error_type") or ""),
    }


def normalize_word(word: str) -> str:
    return " ".join((word or "").strip().split()).lower()


def split_values(value: str, separators: str) -> list[str]:
    if not value:
        return []
    values = [value]
    for sep in separators:
        next_values: list[str] = []
        for item in values:
            next_values.extend(item.split(sep))
        values = next_values
    return [item.strip() for item in values if item.strip()]


def normalize_error_types(value: str) -> str:
    return "|".join(item for item in split_values(value, "|,;") if item != "拼写")


def merge_list_values(old: str, new: str, separators: str, joiner: str) -> str:
    merged: list[str] = []
    seen: set[str] = set()
    for value in split_values(old, separators) + split_values(new, separators):
        key = value.lower()
        if key not in seen:
            merged.append(value)
            seen.add(key)
    return joiner.join(merged)


def _clean_str(val: object) -> str:
    return "" if val is None else str(val).strip()


def default_row(raw: dict[str, Any]) -> dict[str, str]:
    t = today().isoformat()
    word = normalize_word(_clean_str(raw.get("word")))
    return {
        "word": word,
        "meaning": _clean_str(raw.get("meaning")),
        "pos": _clean_str(raw.get("pos")),
        "level": _clean_str(raw.get("level")) or "新词",
        "error_types": normalize_error_types(_clean_str(raw.get("error_types"))),
        "source": _clean_str(raw.get("source")),
        "mnemonic": _clean_str(raw.get("mnemonic")),
        "example": _clean_str(raw.get("example")),
        "next_review": _clean_str(raw.get("next_review")) or t,
        "review_count": _clean_str(raw.get("review_count")) or "0",
        "added_date": _clean_str(raw.get("added_date")) or t,
        "updated_date": _clean_str(raw.get("updated_date")) or t,
    }


def validate_upsert_record(raw: object, context: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError(f"{context}: record must be a JSON object")
    raw_word = raw.get("word")
    if not isinstance(raw_word, str) or not normalize_word(raw_word):
        raise ValueError(f"{context}: missing or invalid word")
    raw_level = raw.get("level")
    if raw_level not in (None, ""):
        if not isinstance(raw_level, str) or raw_level.strip() not in LEVELS:
            raise ValueError(f"{context}: invalid level {raw_level!r} (expected one of {LEVELS})")
    for date_field in ("next_review", "added_date", "updated_date"):
        raw_d = raw.get(date_field)
        if raw_d not in (None, ""):
            if not isinstance(raw_d, str):
                raise ValueError(f"{context}: invalid {date_field} {raw_d!r} (expected YYYY-MM-DD)")
            parsed = parse_date(raw_d)
            if parsed is None or parsed.isoformat() != raw_d.strip():
                raise ValueError(f"{context}: invalid {date_field} {raw_d!r} (expected YYYY-MM-DD)")
    raw_rc = raw.get("review_count")
    if raw_rc not in (None, ""):
        if isinstance(raw_rc, (bool, float)):
            raise ValueError(f"{context}: review_count must be a non-negative integer, got {raw_rc!r}")
        try:
            rc_int = int(str(raw_rc).strip())
        except ValueError as exc:
            raise ValueError(f"{context}: review_count must be a non-negative integer, got {raw_rc!r}") from exc
        if rc_int < 0:
            raise ValueError(f"{context}: review_count cannot be negative, got {rc_int}")
    row = default_row(raw)
    if raw_rc not in (None, ""):
        row["review_count"] = str(int(str(raw_rc).strip()))
    return row


def merge_row(existing: dict[str, str], incoming: dict[str, str]) -> dict[str, str]:
    merged = dict(existing)
    merged["meaning"] = merge_list_values(existing.get("meaning", ""), incoming.get("meaning", ""), ";", ";")
    merged["pos"] = merge_list_values(existing.get("pos", ""), incoming.get("pos", ""), "/;", "/")
    merged["error_types"] = merge_list_values(
        existing.get("error_types", ""),
        incoming.get("error_types", ""),
        "|,;",
        "|",
    )
    merged["source"] = merge_list_values(existing.get("source", ""), incoming.get("source", ""), "|,;", "|")

    for field in ["mnemonic", "example", "level", "next_review"]:
        if not merged.get(field) and incoming.get(field):
            merged[field] = incoming[field]

    merged["review_count"] = existing.get("review_count") or incoming.get("review_count") or "0"
    merged["added_date"] = existing.get("added_date") or incoming.get("added_date") or today().isoformat()
    merged["updated_date"] = today().isoformat()
    return merged


def due_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    t = today()
    return [row for row in rows if parse_date(row.get("next_review")) is None or parse_date(row.get("next_review")) <= t]


def sort_for_review(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(
        rows,
        key=lambda row: (
            parse_date(row.get("next_review")) or date.min,
            LEVEL_PRIORITY.get(row.get("level", ""), 99),
            row.get("word", ""),
        ),
    )


def log_date(timestamp: str) -> date | None:
    try:
        return datetime.fromisoformat(timestamp).date()
    except (TypeError, ValueError):
        return None


def sort_for_daily(rows: list[dict[str, str]], logs: list[dict[str, str]]) -> list[dict[str, str]]:
    cutoff = today() - timedelta(days=7)
    latest: dict[str, dict[str, str]] = {}
    for log in logs:
        if log.get("phase") != "first":
            continue
        occurred = log_date(log.get("timestamp", ""))
        if occurred is None or occurred < cutoff:
            continue
        latest[normalize_word(log.get("word", ""))] = log

    result_priority = {"missed": 0, "uncertain": 1, "mastered": 3}

    def key(row: dict[str, str]) -> tuple[int, int, int, str]:
        last = latest.get(normalize_word(row.get("word", "")), {})
        result_rank = result_priority.get(last.get("result", ""), 2)
        level_rank = LEVEL_PRIORITY.get(row.get("level", ""), 99)
        due = parse_date(row.get("next_review")) or date.min
        overdue_days = max(0, (today() - due).days)
        return (result_rank, level_rank, -overdue_days, row.get("word", ""))

    return sorted(rows, key=key)


def emit_rows(rows: list[dict[str, str]], fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
        return
    if fmt == "tsv":
        for row in rows:
            print("\t".join([row.get("word", ""), row.get("meaning", ""), row.get("level", ""), row.get("error_types", "")]))
        return
    if not rows:
        print("没有匹配的词。")
        return
    for row in rows:
        print(
            f"{row.get('word','')}\t[{row.get('level','')}]\t"
            f"{row.get('meaning','')}\t下次复习: {row.get('next_review','')}"
        )


def cmd_init(_: argparse.Namespace) -> int:
    _assert_store_pair_intact(allow_uninitialized=True)
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        ensure_data_files()
    print(f"Initialized data files under {DATA_DIR}")
    return 0


def _first_log_counts(logs: list[dict[str, str]]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for log in logs:
        if log.get("phase") == "first":
            w = normalize_word(log.get("word", ""))
            if w:
                counts[w] += 1
    return counts


# >>> SHARED: advance_rule >>>
def _may_advance(*, correct: bool, independent: bool, first_today: bool, due: bool) -> bool:
    """Whether an answer may move the next review further out; a miss is scheduled by the caller at once."""
    return correct and independent and first_today and due
# <<< SHARED: advance_rule <<<


def _first_graded_on(logs: list[dict[str, str]], day: date) -> set[str]:
    """Words with a real first pass on `day`; rows seeded by migrate-v2 are history, not today's work."""
    return {
        normalize_word(log["word"])
        for log in logs
        if log["phase"] == "first" and not log["session_id"].startswith("legacy-import-") and log_date(log["timestamp"]) == day
    }


def cmd_validate(_: argparse.Namespace) -> int:
    try:
        _assert_store_pair_intact(allow_uninitialized=False)
    except ValueError as exc:
        print(f"Validation failed:\n- {exc}")
        return 1
    errors: list[str] = []
    for path, expected_fields in ((VOCAB_PATH, VOCAB_FIELDS), (LOG_PATH, LOG_FIELDS)):
        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            hdr = next(csv.reader(handle), [])
        if hdr != expected_fields:
            errors.append(
                f"{path.name}: header mismatch (expected {','.join(expected_fields)}, got {','.join(hdr)})"
            )
    rows = read_csv(VOCAB_PATH, VOCAB_FIELDS)
    raw_logs = read_csv(LOG_PATH, LOG_FIELDS)
    first_counts = _first_log_counts(raw_logs)

    seen: set[str] = set()
    for i, row in enumerate(rows, start=2):
        word = row.get("word", "")
        key = normalize_word(word)
        if not key:
            errors.append(f"vocab.csv line {i}: missing word")
        elif key in seen:
            errors.append(f"vocab.csv line {i}: duplicate word {word}")
        seen.add(key)
        if row.get("level") and row["level"] not in LEVELS:
            errors.append(f"vocab.csv line {i}: invalid level {row['level']}")
        if row.get("next_review") and parse_date(row.get("next_review")) is None:
            errors.append(f"vocab.csv line {i}: invalid next_review {row['next_review']}")
        if row.get("added_date") and parse_date(row.get("added_date")) is None:
            errors.append(f"vocab.csv line {i}: invalid added_date {row['added_date']}")
        if row.get("updated_date") and parse_date(row.get("updated_date")) is None:
            errors.append(f"vocab.csv line {i}: invalid updated_date {row['updated_date']}")
        try:
            rc = int(row.get("review_count") or "0")
            if rc < 0:
                errors.append(f"vocab.csv line {i}: review_count cannot be negative")
            elif key and first_counts[key] < rc:
                errors.append(
                    f"vocab.csv line {i}: word '{word}' has review_count={rc} but only {first_counts[key]} first-pass log(s); "
                    "疑似日志丢失或仅剩表头，请恢复 review_log.csv（若为旧库无日志导入请先运行 migrate-v2 --seed-missing-logs）"
                )
        except ValueError:
            errors.append(f"vocab.csv line {i}: review_count is not an integer")
        if "拼写" in split_values(row.get("error_types", ""), "|,;"):
            errors.append(f"vocab.csv line {i}: obsolete error type 拼写")

    for i, row in enumerate(raw_logs, start=2):
        if not row.get("session_id"):
            errors.append(f"review_log.csv line {i}: missing session_id")
        if row.get("quiz_type") not in QUIZ_TYPES:
            errors.append(f"review_log.csv line {i}: invalid quiz_type {row.get('quiz_type', '')}")
        if row.get("phase") not in PHASES:
            errors.append(f"review_log.csv line {i}: invalid phase {row.get('phase', '')}")
        if row.get("result") not in RESULTS:
            errors.append(f"review_log.csv line {i}: invalid result {row.get('result', '')}")

    if errors:
        print("Validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1

    print(f"Validation passed: {len(rows)} vocab rows, {len(raw_logs)} review log rows.")
    return 0


def cmd_migrate_v2(args: argparse.Namespace) -> int:
    _assert_store_pair_intact(allow_uninitialized=False)
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        _assert_store_pair_intact(allow_uninitialized=False)
        _verify_csv_header(VOCAB_PATH, VOCAB_FIELDS)
        rows = read_csv(VOCAB_PATH, VOCAB_FIELDS)
        logs = [normalize_log_row(row) for row in read_csv(LOG_PATH, LOG_FIELDS)]
        spelling_tags_removed = 0
        for row in rows:
            tags = split_values(row.get("error_types", ""), "|,;")
            if "拼写" in tags:
                row["error_types"] = "|".join(tag for tag in tags if tag != "拼写")
                row["updated_date"] = today().isoformat()
                spelling_tags_removed += 1

        seeded_logs = 0
        if getattr(args, "seed_missing_logs", False):
            first_counts = _first_log_counts(logs)
            ts_now = now_iso()
            for row in rows:
                key = normalize_word(row.get("word", ""))
                try:
                    rc = int(row.get("review_count") or "0")
                except ValueError:
                    continue
                deficit = rc - first_counts[key]
                for n in range(1, max(0, deficit) + 1):
                    logs.append({
                        "timestamp": ts_now,
                        "session_id": f"legacy-import-{n:02d}",
                        "word": row["word"],
                        "quiz_type": "meaning",
                        "phase": "first",
                        "result": "mastered",
                        "user_answer": "",
                        "expected": row.get("meaning", ""),
                        "error_type": "",
                    })
                    seeded_logs += 1

        sessions_by_word: dict[str, set[str]] = {}
        for log in logs:
            if log.get("phase") == "first":
                sessions_by_word.setdefault(normalize_word(log.get("word", "")), set()).add(log.get("session_id", ""))

        review_counts_changed = 0
        for row in rows:
            sessions = {item for item in sessions_by_word.get(normalize_word(row.get("word", "")), set()) if item}
            if sessions:
                new_count = str(len(sessions))
                if row.get("review_count", "0") != new_count:
                    row["review_count"] = new_count
                    review_counts_changed += 1

        save_vocab(rows)
        write_csv(LOG_PATH, LOG_FIELDS, logs)
    print(
        json.dumps(
            {
                "vocab_rows": len(rows),
                "log_rows": len(logs),
                "spelling_tags_removed": spelling_tags_removed,
                "review_counts_changed": review_counts_changed,
                "seeded_logs": seeded_logs,
            },
            ensure_ascii=False,
        )
    )
    return 0


def cmd_upsert(args: argparse.Namespace) -> int:
    _ensure_paths()
    incoming_rows: list[dict[str, str]] = []
    with Path(args.input).open("r", encoding="utf-8-sig") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{args.input}:{line_no}: invalid JSONL: {exc}") from exc
            incoming_rows.append(validate_upsert_record(raw, f"{args.input}:{line_no}"))

    if args.dry_run:
        has_store = _assert_store_pair_intact(allow_uninitialized=True)
        if has_store:
            _verify_csv_header(VOCAB_PATH, VOCAB_FIELDS)
            rows = read_csv(VOCAB_PATH, VOCAB_FIELDS)
        else:
            rows = []
        by_word = {normalize_word(row["word"]): i for i, row in enumerate(rows) if row.get("word")}
        added = 0
        merged = 0
        for incoming in incoming_rows:
            key = normalize_word(incoming["word"])
            if key in by_word:
                rows[by_word[key]] = merge_row(rows[by_word[key]], incoming)
                merged += 1
            else:
                rows.append(incoming)
                by_word[key] = len(rows) - 1
                added += 1
        print(json.dumps({"added": added, "merged": merged, "total": len(rows), "dry_run": True}, ensure_ascii=False))
        return 0

    _assert_store_pair_intact(allow_uninitialized=True)
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        ensure_data_files()
        _verify_csv_header(VOCAB_PATH, VOCAB_FIELDS)
        rows = read_csv(VOCAB_PATH, VOCAB_FIELDS)
        by_word = {normalize_word(row["word"]): i for i, row in enumerate(rows) if row.get("word")}
        added = 0
        merged = 0
        for incoming in incoming_rows:
            key = normalize_word(incoming["word"])
            if key in by_word:
                rows[by_word[key]] = merge_row(rows[by_word[key]], incoming)
                merged += 1
            else:
                rows.append(incoming)
                by_word[key] = len(rows) - 1
                added += 1
        save_vocab(rows)
    print(json.dumps({"added": added, "merged": merged, "total": len(rows), "dry_run": False}, ensure_ascii=False))
    return 0


def cmd_due(args: argparse.Namespace) -> int:
    if args.limit < 0:
        raise ValueError("--limit must be >= 0 (0 means all due rows)")
    rows = sort_for_review(due_rows(load_vocab()))
    if args.limit:
        rows = rows[: args.limit]
    emit_rows(rows, args.format)
    return 0


def cmd_select(args: argparse.Namespace) -> int:
    rows = load_vocab()
    if args.daily and args.added_date:
        print("--daily cannot be combined with --added-date", file=sys.stderr)
        return 2
    if args.added_date:
        target_date = parse_date(args.added_date)
        if target_date is None:
            print(f"无效的加入日期：{args.added_date}；应为 YYYY-MM-DD。", file=sys.stderr)
            return 2
        rows = [row for row in rows if parse_date(row.get("added_date")) == target_date]
    if args.due_only:
        rows = due_rows(rows)
    if args.level:
        wanted = {item.strip() for item in args.level.split(",") if item.strip()}
        rows = [row for row in rows if row.get("level") in wanted]
    # Date batches keep vocab.csv insertion order. Daily sessions prioritize
    # recent first-pass problems, then mastery level and overdue age.
    if args.daily:
        rows = sort_for_daily(rows, load_log())
    elif not args.added_date:
        rows = sort_for_review(rows)
    if args.count is None:
        count = _default_batch_size() if args.daily else 0
    elif args.count < 0:
        print("--count must be >= 0 (0 means all matching rows)", file=sys.stderr)
        return 2
    else:
        count = args.count
    if count > 0:
        rows = rows[:count]
    emit_rows(rows, args.format)
    return 0


def next_level(current: str, result: str) -> str:
    if current not in LEVEL_PRIORITY:
        current = "新词"
    index = LEVEL_PRIORITY[current]
    if result == "mastered":
        return LEVELS[min(index + 1, len(LEVELS) - 1)]
    if current == "新词":
        return "新词"
    return "模糊"


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def recover_grade(_: argparse.Namespace) -> int:
    _ensure_paths()
    pending = DATA_DIR / ".grade-pending"
    if not pending.exists():
        print("没有待恢复评分")
        return 0
    manifest = pending / "manifest.json"
    if not manifest.exists():
        # No live file is replaced until the complete manifest is published.
        shutil.rmtree(pending)
        print("已清理未开始提交的评分；可重试")
        return 0
    states = json.loads(manifest.read_text(encoding="utf-8"))
    names = ("vocab.csv", "review_log.csv")
    if set(states) != set(names):
        raise ValueError("恢复清单无效，保留现场")
    for name in names:
        state = states[name]
        if file_hash(pending / (name + ".old")) != state["old"]:
            raise ValueError("恢复备份校验失败，保留现场")
        if not (DATA_DIR / name).exists() or file_hash(DATA_DIR / name) not in {state["old"], state["new"]}:
            raise ValueError("词库或日志出现外部变更，禁止覆盖；保留现场")
    committed = all(file_hash(DATA_DIR / name) == states[name]["new"] for name in names)
    if not committed:
        for name in names:
            restore = pending / (name + ".restore")
            shutil.copy2(pending / (name + ".old"), restore)
            os.replace(restore, DATA_DIR / name)
        if any(file_hash(DATA_DIR / name) != states[name]["old"] for name in names):
            raise ValueError("回滚读回失败，保留现场")
    shutil.rmtree(pending)
    print("评分已完整提交，不要重评" if committed else "评分已回滚，可重试原批次")
    return 0


def apply_grades(records: list[dict[str, str]]) -> int:
    _ensure_paths()
    if not records:
        raise ValueError("评分批次为空")
    pending = DATA_DIR / ".grade-pending"
    # ponytail: serialize this local CSV store; use a database if concurrent writers are needed.
    if not VOCAB_PATH.is_file() or not LOG_PATH.is_file():
        raise ValueError("缺少词库或日志，请先完成首次 init")
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        try:
            pending.mkdir()
        except FileExistsError:
            raise ValueError("存在未完成或正在执行的评分；停止其他写入，核对后运行 recover-grade")
        try:
            originals = {p.name: file_hash(p) for p in (VOCAB_PATH, LOG_PATH)}
            for path, fields in ((VOCAB_PATH, VOCAB_FIELDS), (LOG_PATH, LOG_FIELDS)):
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    if next(csv.reader(handle), []) != fields:
                        raise ValueError(f"{path.name} 表头不匹配；先检查版本，不自动迁移")
            rows = read_csv(VOCAB_PATH, VOCAB_FIELDS)
            logs = [normalize_log_row(row) for row in read_csv(LOG_PATH, LOG_FIELDS)]
            by_word = {normalize_word(row["word"]): row for row in rows}
            if len(by_word) != len(rows) or "" in by_word:
                raise ValueError("词库存在空词或重复词，请先检查")
            seen = {(log["session_id"], normalize_word(log["word"]), log["phase"]): log for log in logs}
            first_counts = _first_log_counts(logs)
            graded_today = _first_graded_on(logs, today())
            messages = []
            allowed = {"word", "result", "session_id", "phase", "quiz_type", "answer", "expected", "error_type"}
            for raw in records:
                if not isinstance(raw, dict) or set(raw) - allowed or any(not isinstance(value, str) for value in raw.values()):
                    raise ValueError("评分须为已知字段组成的字符串对象")
                key = normalize_word(raw.get("word", ""))
                if key not in by_word:
                    raise ValueError(f"未找到：{key}")
                row = by_word[key]
                try:
                    rc = int(row.get("review_count") or "0")
                except ValueError as exc:
                    raise ValueError(f"{key}: review_count 不是整数") from exc
                if rc > 0 and first_counts[key] < rc:
                    raise ValueError(
                        f"{key}: 词表 review_count={rc} 大于日志首轮记录数（{first_counts[key]}），疑似日志丢失或为空表头；"
                        "禁止直接评分以免重复计次。请先恢复 review_log.csv，若为旧库无日志导入请先运行 migrate-v2 --seed-missing-logs"
                    )
                result = canonical_result(raw.get("result", ""))
                session_id = raw.get("session_id", "").strip() or f"{today().isoformat()}-default"
                phase = raw.get("phase", "first")
                quiz_type = raw.get("quiz_type", "meaning")
                if result not in RESULTS or phase not in PHASES or quiz_type not in QUIZ_TYPES:
                    raise ValueError(f"{key}: 无效 result、phase 或 quiz_type")
                identity = (session_id, key, phase)
                if identity in seen:
                    raise ValueError(f"{key}: session {session_id} already has a {phase} result")
                first = seen.get((session_id, key, "first"))
                if phase == "repair" and (not first or first["result"] == "mastered"):
                    raise ValueError(f"{key}: repair requires an uncertain/missed first-pass result")
                row = by_word[key]
                old_level = row.get("level") or "新词"
                held = ""
                if phase == "first":
                    # A miss always takes effect; only a correct answer can be held back.
                    if result == "mastered" and not _may_advance(
                        correct=True, independent=True, first_today=key not in graded_today, due=bool(due_rows([row])),
                    ):
                        held = "今天已记过首轮" if key in graded_today else "未到期"
                    row["review_count"] = str(int(row.get("review_count") or "0") + 1)
                    first_counts[key] += 1
                    graded_today.add(key)
                    if not held:
                        row["level"] = next_level(old_level, result)
                        interval = CORRECT_INTERVALS[row["level"]] if result == "mastered" else WRONG_INTERVAL_DAYS
                        row["next_review"] = (today() + timedelta(days=interval)).isoformat()
                        row["updated_date"] = today().isoformat()
                log = normalize_log_row({
                    "timestamp": now_iso(), "session_id": session_id, "word": row["word"],
                    "quiz_type": quiz_type, "phase": phase, "result": result,
                    "user_answer": raw.get("answer", ""), "expected": raw.get("expected") or row.get("meaning", ""),
                    "error_type": raw.get("error_type", ""),
                })
                logs.append(log)
                seen[identity] = log
                messages.append(f"{key}: {phase} {result}; {old_level} -> {row['level']}; next_review={row['next_review']}" + (f"（等级和到期日不变：{held}）" if held else ""))
            states = {}
            for path, fields, values in ((VOCAB_PATH, VOCAB_FIELDS, rows), (LOG_PATH, LOG_FIELDS, logs)):
                shutil.copy2(path, pending / (path.name + ".old"))
                if path == VOCAB_PATH and all(record.get("phase", "first") == "repair" for record in records):
                    shutil.copy2(path, pending / (path.name + ".new"))
                else:
                    write_csv(pending / (path.name + ".new"), fields, values)
                if file_hash(path) != originals[path.name] or file_hash(pending / (path.name + ".old")) != originals[path.name]:
                    raise ValueError("评分期间主存发生变化，本批次未提交")
                states[path.name] = {"old": originals[path.name], "new": file_hash(pending / (path.name + ".new"))}
            manifest_temp = pending / "manifest.tmp"
            manifest_temp.write_text(json.dumps(states), encoding="utf-8")
            os.replace(manifest_temp, pending / "manifest.json")
            for path in (VOCAB_PATH, LOG_PATH):
                if file_hash(path) != states[path.name]["old"]:
                    raise ValueError("提交前检测到外部变更；保留现场")
                os.replace(pending / (path.name + ".new"), path)
            if any(file_hash(DATA_DIR / name) != state["new"] for name, state in states.items()):
                raise ValueError("评分读回不一致；保留现场")
        except BaseException:
            if not (pending / "manifest.json").exists():
                shutil.rmtree(pending)
            raise
        shutil.rmtree(pending)
    if len(messages) == 1:
        print(messages[0])
    else:
        print(json.dumps({"recorded": len(records), "results": dict(Counter(log["result"] for log in logs[-len(records):]))}, ensure_ascii=False))
    return 0


def cmd_grade(args: argparse.Namespace) -> int:
    fields = ("word", "result", "session_id", "phase", "quiz_type", "answer", "expected", "error_type")
    return apply_grades([{field: getattr(args, field) for field in fields}])


def cmd_grade_batch(args: argparse.Namespace) -> int:
    with Path(args.input).open(encoding="utf-8-sig") as handle:
        records = [json.loads(line) for line in handle if line.strip()]
    return apply_grades(records)


def cmd_stats(args: argparse.Namespace) -> int:
    if args.recent < 0:
        raise ValueError("--recent must be >= 0 (0 means all first-pass logs)")
    rows = load_vocab()
    logs = load_log()
    level_counts = Counter(row.get("level", "") for row in rows)
    error_counts: Counter[str] = Counter()
    for row in rows:
        for item in split_values(row.get("error_types", ""), "|,;"):
            error_counts[item] += 1

    first_pass_logs = [row for row in logs if row.get("phase") == "first"]
    recent_logs = first_pass_logs[-args.recent :] if args.recent else first_pass_logs
    recent_problems = [row for row in recent_logs if row.get("result") in {"uncertain", "missed"}]
    problem_error_counts: Counter[str] = Counter()
    for row in recent_problems:
        for item in split_values(row.get("error_type", ""), "|,;"):
            if item != "拼写":
                problem_error_counts[item] += 1

    quiz_counts = Counter(row.get("quiz_type", "") for row in recent_logs)
    result_counts = Counter(row.get("result", "") for row in recent_logs)

    payload = {
        "total_words": len(rows),
        "levels": {level: level_counts.get(level, 0) for level in LEVELS},
        "error_types": dict(error_counts.most_common()),
        "recent_first_pass_count": len(recent_logs),
        "recent_first_pass_results": {result: result_counts.get(result, 0) for result in RESULTS},
        "recent_quiz_types": {quiz_type: quiz_counts.get(quiz_type, 0) for quiz_type in QUIZ_TYPES},
        "recent_problem_count": len(recent_problems),
        "recent_problem_error_types": dict(problem_error_counts.most_common()),
        "recent_problem_words": [row.get("word", "") for row in recent_problems[-20:]],
    }
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"总词数：{payload['total_words']}")
        print("掌握程度：")
        for level in LEVELS:
            print(f"  {level}: {payload['levels'][level]}")
        print("易错类型：")
        for key, value in error_counts.most_common():
            print(f"  {key}: {value}")
        print(f"最近首轮检验数：{payload['recent_first_pass_count']}")
        print("最近首轮结果：")
        for result in RESULTS:
            print(f"  {result}: {payload['recent_first_pass_results'][result]}")
        print(f"最近问题词数：{payload['recent_problem_count']}")
        if problem_error_counts:
            print("最近问题类型：")
            for key, value in problem_error_counts.most_common():
                print(f"  {key}: {value}")
    return 0


def cmd_cram(args: argparse.Namespace) -> int:
    if args.limit < 0:
        raise ValueError("--limit must be >= 0 (0 means all matching rows)")
    wanted = {item.strip() for item in args.level.split(",") if item.strip()}
    rows = [row for row in load_vocab() if row.get("level") in wanted]
    rows = sort_for_review(rows)
    if args.limit:
        rows = rows[: args.limit]
    if args.format == "json":
        print(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    else:
        if not rows:
            print("没有需要生成速记的词。")
        for row in rows:
            hook = row.get("mnemonic") or row.get("example") or ""
            print(f"- {row.get('word','')} - {row.get('meaning','')} - {hook}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="考研英语难词复习调度器")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create CSV data files if missing").set_defaults(func=cmd_init)
    sub.add_parser("validate", help="validate CSV data integrity").set_defaults(func=cmd_validate)
    mig = sub.add_parser("migrate-v2", help="normalize logs and remove obsolete spelling tags")
    mig.add_argument("--seed-missing-logs", action="store_true", help="seed legacy baseline logs when review_count exceeds recorded first-pass logs")
    mig.set_defaults(func=cmd_migrate_v2)

    upsert = sub.add_parser("upsert", help="add or merge JSONL word-card records")
    upsert.add_argument("--input", required=True, help="JSONL file containing word-card records")
    upsert.add_argument("--dry-run", action="store_true")
    upsert.set_defaults(func=cmd_upsert)

    due = sub.add_parser("due", help="list words due for review")
    due.add_argument("--limit", type=int, default=0)
    due.add_argument("--format", choices=["table", "json", "tsv"], default="table")
    due.set_defaults(func=cmd_due)

    select = sub.add_parser("select", help="select words for a quiz")
    select.add_argument("--count", type=int, default=None, help="maximum rows; 0 means all matching rows; omitted uses profile vocab_batch_size for --daily")
    select.add_argument("--level", default="")
    select.add_argument("--due-only", action="store_true")
    select.add_argument("--added-date", default="", help="select rows added on YYYY-MM-DD")
    select.add_argument("--daily", action="store_true", help="prioritize recent first-pass problems and high-risk due words")
    select.add_argument("--format", choices=["table", "json", "tsv"], default="json")
    select.set_defaults(func=cmd_select)

    grade = sub.add_parser("grade", help="grade one word and update scheduling")
    grade.add_argument("word")
    grade.add_argument("result", choices=RESULTS + list(RESULT_ALIASES))
    grade.add_argument("--session-id", default="")
    grade.add_argument("--phase", choices=PHASES, default="first")
    grade.add_argument("--quiz-type", choices=QUIZ_TYPES, default="meaning")
    grade.add_argument("--answer", default="")
    grade.add_argument("--expected", default="")
    grade.add_argument("--error-type", default="")
    grade.set_defaults(func=cmd_grade)

    batch = sub.add_parser("grade-batch", help="validate and grade one JSONL batch together")
    batch.add_argument("--input", required=True)
    batch.set_defaults(func=cmd_grade_batch)
    sub.add_parser("recover-grade", help="reconcile an interrupted grade after stopping other writers").set_defaults(func=recover_grade)

    stats = sub.add_parser("stats", help="summarize levels and error types")
    stats.add_argument("--recent", type=int, default=50)
    stats.add_argument("--format", choices=["text", "json"], default="text")
    stats.set_defaults(func=cmd_stats)

    cram = sub.add_parser("cram", help="list words for a pre-exam cram sheet")
    cram.add_argument("--level", default="新词,模糊")
    cram.add_argument("--limit", type=int, default=0)
    cram.add_argument("--format", choices=["markdown", "json"], default="markdown")
    cram.set_defaults(func=cmd_cram)

    return parser


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args()
    try:
        _ensure_paths()
        return int(args.func(args))
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
