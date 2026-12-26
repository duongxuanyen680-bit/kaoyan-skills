#!/usr/bin/env python3
"""Deterministic storage, mapping, statistics, and redo tools for kaoyan politics."""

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
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_ROOT = SKILL_ROOT / "data"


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


def _resolve_data_root() -> Path:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_POLITICS_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("politics_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
        if explicit_prof:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.politics_dir，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json 或设置 KAOYAN_POLITICS_DATA_DIR。"
            )
    return DEFAULT_DATA_ROOT


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _local_tz():
    loaded = _load_active_profile()
    tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai") if loaded else "Asia/Shanghai"
    return _resolve_tz(tz_name) or _resolve_tz("Asia/Shanghai") or timezone(timedelta(hours=8))


def _today_local() -> date:
    return _utc_now().astimezone(_local_tz()).date()


DATA_ROOT: Path | None = None
DATA_DIR: Path | None = None
INBOX_DIR: Path | None = None
PROCESSED_DIR: Path | None = None
CONFIG_PATH: Path | None = None
QUESTIONS_PATH: Path | None = None
ATTEMPTS_PATH: Path | None = None
MAP_PATH: Path | None = None


def _ensure_paths() -> None:
    global DATA_ROOT, DATA_DIR, INBOX_DIR, PROCESSED_DIR, CONFIG_PATH, QUESTIONS_PATH, ATTEMPTS_PATH, MAP_PATH
    if DATA_ROOT is None:
        DATA_ROOT = _resolve_data_root()
    if DATA_DIR is None:
        DATA_DIR = DATA_ROOT / "data"
    if INBOX_DIR is None:
        INBOX_DIR = DATA_ROOT / "inbox"
    if PROCESSED_DIR is None:
        PROCESSED_DIR = DATA_ROOT / "processed"
    if CONFIG_PATH is None:
        CONFIG_PATH = DATA_ROOT / "config.json"
    if QUESTIONS_PATH is None:
        QUESTIONS_PATH = DATA_DIR / "questions.csv"
    if ATTEMPTS_PATH is None:
        ATTEMPTS_PATH = DATA_DIR / "attempts.csv"
    if MAP_PATH is None:
        MAP_PATH = DATA_DIR / "chapter-map.csv"

DEFAULT_CONFIG = {
    "source_version": "custom",
    "source": "习题集",
    "batch_chapter_basis": "教材章节",
    "source_chapter_field_meaning": "批次目录章节名（兼容字段名 source_chapter）",
    "inbox_layout": "科目 章节\\图片（日期子目录可选）",
    "undated_batch_date_policy": "processing_date",
    "mapping_version": "custom",
    "mapping_pdf_dir": "",
    "mapping_source_csv": "",
    "mapping_pdf_files": [],
    "mapping_subjects": [],
    "mapping_expected_coverage": {},
}

SUBJECTS = ["马原", "毛中特", "新思想", "史纲", "思修法基", "时政"]
QTYPES = ["单选", "多选"]
ROOT_CAUSES = ["知识空白", "记忆不准", "概念混淆", "材料理解", "审题失误", "时政盲区", "作答失误"]
PERFORMANCES = ["单选误选", "多选漏选", "多选错选", "多选漏且错", "蒙对", "犹豫后对", "确定做对"]
WRONG_PERFORMANCES = {"单选误选", "多选漏选", "多选错选", "多选漏且错"}
REDO_STATUSES = ["未重做", "重做已对", "重做仍错"]
ATTEMPT_TYPES = ["initial", "redo"]

QUESTIONS_FIELDS = [
    "question_id",
    "source_version",
    "source",
    "subject",
    "source_chapter",
    "qtype",
    "question_no",
    "mapped_unit",
    "confirmed_concept",
    "root_cause",
    "performance",
    "my_answer",
    "correct_answer",
    "lesson",
    "first_seen",
    "last_seen",
    "attempt_count",
    "wrong_count",
    "redo_status",
    "last_redo_date",
    "evidence_paths",
]

ATTEMPTS_FIELDS = [
    "attempt_id",
    "timestamp",
    "batch_id",
    "question_id",
    "attempt_type",
    "performance",
    "my_answer",
    "correct_answer",
    "root_cause",
    "evidence_paths",
]

LEGACY_QUESTIONS_FIELDS = QUESTIONS_FIELDS.copy()
LEGACY_ATTEMPTS_FIELDS = ATTEMPTS_FIELDS.copy()
QUESTIONS_FIELDS += ["source_kind", "paper_no", "question_text", "analysis", "event_context"]
ATTEMPTS_FIELDS += ["lesson", "analysis", "event_context"]

MAP_FIELDS = [
    "subject",
    "mapped_chapter",
    "mapped_unit",
    "qtype",
    "question_no",
    "source_file",
    "source_page",
    "source_row",
    "source_sha256",
    "source_manifest_sha256",
]

SOURCE_FIELDS = [
    "subject",
    "mapped_chapter",
    "mapped_unit",
    "single_numbers",
    "multiple_numbers",
    "source_file",
    "source_page",
    "source_row",
    "source_note",
]

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".heic"}


class PoliticsError(Exception):
    pass


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def id_component(value: object) -> str:
    return clean(value).replace("|", "／")


def normalize_answer(value: object) -> str:
    return "".join(ch for ch in clean(value).upper() if ch.isalnum())


def parse_iso_date(value: str, field: str = "date") -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise PoliticsError(f"{field} 必须为 YYYY-MM-DD：{value}") from exc


def parse_iso_timestamp(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise PoliticsError(f"timestamp 不是 ISO 时间：{value}") from exc


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_config() -> dict:
    _ensure_paths()
    if not CONFIG_PATH.exists():
        raise PoliticsError(f"缺少配置文件，请先运行 init：{CONFIG_PATH}")
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PoliticsError(f"无法读取 config.json：{exc}") from exc
    for key in DEFAULT_CONFIG:
        if key not in config:
            raise PoliticsError(f"config.json 缺少字段：{key}")
    return config


def _format_csv(rows: list[dict[str, object]], fields: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def write_json_if_missing(path: Path, value: dict) -> None:
    if path.exists():
        return
    _atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_csv(path: Path, fields: list[str]) -> None:
    if path.exists():
        return
    _atomic_write_text(path, _format_csv([], fields), encoding="utf-8")


def read_csv_strict(path: Path, fields: list[str]) -> list[dict[str, str]]:
    if not path.exists():
        raise PoliticsError(f"缺少数据文件，请先运行 init：{path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        legacy = (
            fields == QUESTIONS_FIELDS and reader.fieldnames == LEGACY_QUESTIONS_FIELDS
        ) or (
            fields == ATTEMPTS_FIELDS and reader.fieldnames == LEGACY_ATTEMPTS_FIELDS
        )
        if reader.fieldnames != fields and not legacy:
            raise PoliticsError(
                f"{path.name} 表头不匹配。\n期望：{','.join(fields)}\n实际：{','.join(reader.fieldnames or [])}"
            )
        rows = list(reader)
        for row in rows:
            if None in row or any(value is None for value in row.values()):
                raise PoliticsError(f"{path.name} 存在列数不匹配的数据行")
            if legacy:
                for field in fields:
                    if field == "source_kind":
                        default_kind = "肖1000" if row.get("source") == "肖1000" else "习题集"
                        row.setdefault(field, default_kind)
                    else:
                        row.setdefault(field, "")
        return rows


def _write_temp_csv(target: Path, rows: list[dict[str, object]], fields: list[str]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    content = _format_csv(rows, fields)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        return tmp_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def write_two_csv_atomic(
    questions: list[dict[str, object]], attempts: list[dict[str, object]]
) -> None:
    _ensure_paths()
    q_old = QUESTIONS_PATH.read_bytes() if QUESTIONS_PATH.exists() else None
    a_old = ATTEMPTS_PATH.read_bytes() if ATTEMPTS_PATH.exists() else None
    q_tmp = _write_temp_csv(QUESTIONS_PATH, questions, QUESTIONS_FIELDS)
    a_tmp: Path | None = None
    try:
        a_tmp = _write_temp_csv(ATTEMPTS_PATH, attempts, ATTEMPTS_FIELDS)
        os.replace(q_tmp, QUESTIONS_PATH)
        q_tmp = None
        os.replace(a_tmp, ATTEMPTS_PATH)
        a_tmp = None
    except Exception:
        if q_old is None:
            QUESTIONS_PATH.unlink(missing_ok=True)
        else:
            QUESTIONS_PATH.write_bytes(q_old)
        if a_old is None:
            ATTEMPTS_PATH.unlink(missing_ok=True)
        else:
            ATTEMPTS_PATH.write_bytes(a_old)
        if q_tmp is not None:
            q_tmp.unlink(missing_ok=True)
        if a_tmp is not None:
            a_tmp.unlink(missing_ok=True)
        raise


def write_single_csv_atomic(
    path: Path, rows: list[dict[str, object]], fields: list[str]
) -> None:
    _atomic_write_text(path, _format_csv(rows, fields), encoding="utf-8")


def cmd_init(_args: argparse.Namespace) -> int:
    _ensure_paths()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        INBOX_DIR.mkdir(parents=True, exist_ok=True)
        (INBOX_DIR / "模拟题错题").mkdir(exist_ok=True)
        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        write_json_if_missing(CONFIG_PATH, DEFAULT_CONFIG)
        ensure_csv(QUESTIONS_PATH, QUESTIONS_FIELDS)
        ensure_csv(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
        ensure_csv(MAP_PATH, MAP_FIELDS)
    print(f"已初始化：{DATA_ROOT}")
    print(f"  inbox：{INBOX_DIR}")
    print(f"  processed：{PROCESSED_DIR}")
    print(f"  questions：{QUESTIONS_PATH}")
    print(f"  attempts：{ATTEMPTS_PATH}")
    print(f"  chapter map：{MAP_PATH}")
    return 0


def cmd_migrate(_args: argparse.Namespace) -> int:
    _ensure_paths()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
        for row in questions:
            if row.get("source_kind") == "肖1000" and row.get("source") != "肖1000":
                row["source_kind"] = "习题集"
        legacy = False
        for path, fields in ((QUESTIONS_PATH, QUESTIONS_FIELDS), (ATTEMPTS_PATH, ATTEMPTS_FIELDS)):
            with path.open(encoding="utf-8-sig", newline="") as handle:
                legacy |= next(csv.reader(handle)) != fields
        if legacy:
            backup = DATA_DIR / ("pre-mock-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
            backup.mkdir()
            for path in (QUESTIONS_PATH, ATTEMPTS_PATH):
                shutil.copy2(path, backup / path.name)
            write_two_csv_atomic(questions, attempts)
            print(f"已备份并扩展表头：{backup}")
        (INBOX_DIR / "模拟题错题").mkdir(exist_ok=True)
    print(f"兼容准备完成：questions={len(questions)} attempts={len(attempts)}")
    return 0


def expand_number_cell(raw: str, row_label: str) -> list[int]:
    raw = clean(raw)
    if not raw:
        return []
    numbers: list[int] = []
    for token in re.split(r"[,，、;；\s]+", raw):
        if not token:
            continue
        match = re.fullmatch(r"(\d+)(?:\s*[-—–~～]\s*(\d+))?", token)
        if not match:
            raise PoliticsError(f"无法解析题号片段 {token!r}（{row_label}）")
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start <= 0 or end < start or end - start > 1000:
            raise PoliticsError(f"无效题号范围 {token!r}（{row_label}）")
        numbers.extend(range(start, end + 1))
    return numbers


def mapping_pdf_state(config: dict) -> tuple[str, dict[str, str]]:
    root = Path(config["mapping_pdf_dir"])
    file_hashes: dict[str, str] = {}
    manifest = hashlib.sha256()
    for name in config["mapping_pdf_files"]:
        path = root / name
        if not path.exists():
            raise PoliticsError(f"映射 PDF 不存在：{path}")
        file_hash = sha256_file(path)
        file_hashes[name] = file_hash
        manifest.update(name.encode("utf-8"))
        manifest.update(b"\0")
        manifest.update(file_hash.encode("ascii"))
        manifest.update(b"\n")
    return manifest.hexdigest(), file_hashes


def assert_complete_coverage(output: list[dict[str, object]], config: dict) -> None:
    for subject, by_type in config["mapping_expected_coverage"].items():
        for qtype, maximum in by_type.items():
            actual = {
                int(row["question_no"])
                for row in output
                if row["subject"] == subject and row["qtype"] == qtype
            }
            expected = set(range(1, int(maximum) + 1))
            missing = sorted(expected - actual)
            unexpected = sorted(actual - expected)
            if missing or unexpected:
                detail: list[str] = []
                if missing:
                    detail.append("缺失 " + ",".join(map(str, missing)))
                if unexpected:
                    detail.append("越界 " + ",".join(map(str, unexpected)))
                raise PoliticsError(f"{subject}/{qtype} 覆盖不完整：{'；'.join(detail)}")


def compile_map(config: dict, source_csv: Path) -> tuple[list[dict[str, object]], str]:
    source_rows = read_csv_strict(source_csv, SOURCE_FIELDS)
    manifest_hash, file_hashes = mapping_pdf_state(config)
    allowed_subjects = set(config["mapping_subjects"])
    output: list[dict[str, object]] = []
    signatures: set[tuple[str, ...]] = set()
    for index, row in enumerate(source_rows, start=2):
        label = f"chapter-source.csv 第 {index} 行"
        subject = clean(row["subject"])
        mapped_chapter = clean(row["mapped_chapter"])
        mapped_unit = clean(row["mapped_unit"])
        source_file = clean(row["source_file"])
        source_row = clean(row["source_row"])
        if subject not in allowed_subjects:
            raise PoliticsError(f"{label}: 无效科目 {subject}")
        if not mapped_chapter or not mapped_unit:
            raise PoliticsError(f"{label}: 缺少章节或复习单元")
        if source_file not in file_hashes:
            raise PoliticsError(f"{label}: 来源文件不在 mapping_pdf_files 中：{source_file}")
        try:
            source_page = int(clean(row["source_page"]))
        except ValueError as exc:
            raise PoliticsError(f"{label}: source_page 不是整数") from exc
        if source_page <= 0 or not source_row:
            raise PoliticsError(f"{label}: 缺少有效来源页码或来源行")
        emitted = 0
        for qtype, field in (("单选", "single_numbers"), ("多选", "multiple_numbers")):
            row_label = f"{subject}/{mapped_chapter}/{mapped_unit}/{qtype}"
            for number in expand_number_cell(row[field], row_label):
                signature = (subject, mapped_chapter, mapped_unit, qtype, str(number))
                if signature in signatures:
                    raise PoliticsError(f"{label}: 映射完全重复：{'/'.join(signature)}")
                signatures.add(signature)
                output.append(
                    {
                        "subject": subject,
                        "mapped_chapter": mapped_chapter,
                        "mapped_unit": mapped_unit,
                        "qtype": qtype,
                        "question_no": str(number),
                        "source_file": source_file,
                        "source_page": str(source_page),
                        "source_row": source_row,
                        "source_sha256": file_hashes[source_file],
                        "source_manifest_sha256": manifest_hash,
                    }
                )
                emitted += 1
        if emitted == 0:
            raise PoliticsError(f"{label}: 单选和多选题号均为空")
    assert_complete_coverage(output, config)
    return output, manifest_hash


def cmd_build_map(args: argparse.Namespace) -> int:
    _ensure_paths()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        config = load_config()
        source_csv = Path(args.source or config["mapping_source_csv"])
        output, manifest_hash = compile_map(config, source_csv)
        write_single_csv_atomic(MAP_PATH, output, MAP_FIELDS)
    key_counts = Counter(
        (row["subject"], row["mapped_chapter"], row["qtype"], row["question_no"])
        for row in output
    )
    ambiguous = sum(1 for count in key_counts.values() if count > 1)
    print(f"已生成章节级索引：{MAP_PATH}")
    print(f"  映射行：{len(output)}")
    print(f"  同章节同题型同题号多候选：{ambiguous}")
    for subject in config["mapping_subjects"]:
        count = sum(1 for row in output if row["subject"] == subject)
        print(f"  {subject}：{count}")
    print(f"  PDF 清单 SHA-256：{manifest_hash}")
    print("注意：mapped_unit 只是宽泛复习单元，不是每道题的具体考点。")
    return 0


def normalized_chapter(value: str) -> str:
    return re.sub(r"[\s·・,，、~～—–\-（）()]", "", clean(value))


def chapter_matches(query: str, mapped: str) -> bool:
    q = normalized_chapter(query)
    m = normalized_chapter(mapped)
    return bool(q and m and (q in m or m in q))


def cmd_lookup(args: argparse.Namespace) -> int:
    _ensure_paths()
    if args.number <= 0:
        raise PoliticsError("--number 必须大于 0")
    rows = read_csv_strict(MAP_PATH, MAP_FIELDS)
    base = [
        row
        for row in rows
        if row["subject"] == args.subject
        and row["qtype"] == args.qtype
        and row["question_no"] == str(args.number)
    ]
    matches = [row for row in base if chapter_matches(args.chapter, row["mapped_chapter"])]
    result = {
        "query": {
            "subject": args.subject,
            "chapter": args.chapter,
            "chapter_basis": "教材章节",
            "qtype": args.qtype,
            "question_no": args.number,
        },
        "match_count": len(matches),
        "matches": matches,
        "alternative_chapters": [] if matches else sorted({row["mapped_chapter"] for row in base}),
        "note": "对应表只提供章节/复习单元候选，不提供具体考点。",
    }
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if matches:
            for row in matches:
                print(f"{row['mapped_chapter']} | {row['mapped_unit']} | 来源行 {row['source_row']}")
        else:
            print("未找到当前章节匹配。")
            if result["alternative_chapters"]:
                print("同科目同题型同题号的其他章节：" + "、".join(result["alternative_chapters"]))
        print(result["note"])
    return 0


def required(record: dict, name: str) -> str:
    value = clean(record.get(name))
    if not value:
        raise PoliticsError(f"记录缺少必填字段：{name}")
    return value


def validate_mock_location(subject: str, location: str) -> None:
    if not location or location in {"不确定", "未知"} or re.search(r"待确认|待核实|待定位|待补充|未定位", location):
        raise PoliticsError("模拟题须先核实政治背诵页的具体章节及知识点，不能留空或待确认")
    if subject == "时政" and location.startswith("教材外时政专题 · ") and location.removeprefix("教材外时政专题 · ").strip():
        return
    page_subject = "道法" if subject == "思修法基" else subject
    valid_prefixes = (f"政治背诵 · {page_subject} · ", f"政治背诵 · {subject} · ", f"章节 · {subject} · ", f"{subject} · ")
    matched = next((pfx for pfx in valid_prefixes if location.startswith(pfx)), None)
    chapter = location.removeprefix(matched) if matched else ""
    if not matched or not chapter.strip():
        raise PoliticsError("模拟题对应章节须标明科目与具体章节/知识点（如 章节 · 马原 · 第二章 唯物辩证法）；纯时政用 教材外时政专题 · 具体事件")


def validate_answer_pattern(
    qtype: str, performance: str, my_answer: str, correct_answer: str
) -> None:
    mine = set(normalize_answer(my_answer))
    correct = set(normalize_answer(correct_answer))
    if not mine or not correct:
        raise PoliticsError("我的答案和正确答案必须包含可识别的选项")
    if not (mine | correct) <= set("ABCD"):
        raise PoliticsError("答案只能包含 A、B、C、D 选项")
    if qtype == "单选" and (len(mine) != 1 or len(correct) != 1):
        raise PoliticsError("单选题的我的答案和正确答案都必须只有一个选项")
    if performance in {"蒙对", "犹豫后对", "确定做对"}:
        if mine != correct:
            raise PoliticsError(f"{performance} 要求我的答案与正确答案一致")
        return
    if qtype == "单选":
        if performance != "单选误选":
            raise PoliticsError(f"单选题不能使用作答表现：{performance}")
        if mine == correct:
            raise PoliticsError("单选误选要求我的答案与正确答案不同")
        return
    if performance not in {"多选漏选", "多选错选", "多选漏且错"}:
        raise PoliticsError(f"多选题不能使用作答表现：{performance}")
    omitted = correct - mine
    extra = mine - correct
    derived = (
        "多选漏且错"
        if omitted and extra
        else "多选漏选"
        if omitted
        else "多选错选"
        if extra
        else ""
    )
    if derived != performance:
        raise PoliticsError(
            f"答案集合推导为 {derived or '答案一致'}，与作答表现 {performance} 不一致"
        )


VALID_SOURCE_KINDS = {"习题集", "肖1000", "模拟题"}


def normalize_record(record: dict) -> dict[str, str]:
    if record.get("confirmed") is not True:
        raise PoliticsError("记录未明确 confirmed=true；不得写入暂定诊断")
    batch_id = required(record, "batch_id")
    source_version = required(record, "source_version")
    source = required(record, "source")
    raw_kind = clean(record.get("source_kind"))
    if not raw_kind:
        source_kind = "模拟题" if clean(record.get("paper_no")) else ("肖1000" if source == "肖1000" else "习题集")
    elif raw_kind not in VALID_SOURCE_KINDS:
        raise PoliticsError("source_kind 必须为 习题集、肖1000 或 模拟题")
    elif raw_kind == "肖1000" and source != "肖1000":
        source_kind = "习题集"
    else:
        source_kind = raw_kind
    mock = source_kind == "模拟题"
    paper_no = required(record, "paper_no") if mock else ""
    if mock and not re.search(r"(?:19|20)\d{2}", source_version):
        raise PoliticsError("模拟题 source_version 必须包含经确认的四位资料年份")
    subject = required(record, "subject")
    source_chapter = clean(record.get("source_chapter")) if mock else required(record, "source_chapter")
    qtype = required(record, "qtype")
    mapped_unit = clean(record.get("mapped_unit")) if mock else required(record, "mapped_unit")
    if mock:
        validate_mock_location(subject, mapped_unit)
    confirmed_concept = required(record, "confirmed_concept")
    performance = required(record, "performance")
    root_cause = clean(record.get("root_cause")) if performance == "确定做对" else required(record, "root_cause")
    my_answer = required(record, "my_answer")
    correct_answer = required(record, "correct_answer")
    lesson = clean(record.get("lesson")) if performance == "确定做对" else required(record, "lesson")
    seen_date = required(record, "seen_date")
    attempt_type = required(record, "attempt_type")
    parse_iso_date(seen_date, "seen_date")
    if subject not in SUBJECTS:
        raise PoliticsError(f"无效科目：{subject}")
    if qtype not in QTYPES:
        raise PoliticsError(f"无效题型：{qtype}")
    if root_cause not in ROOT_CAUSES and not (performance == "确定做对" and not root_cause):
        raise PoliticsError(f"无效根因：{root_cause}")
    if performance == "确定做对" and (root_cause or lesson):
        raise PoliticsError("确定做对不填写新的根因或教训，原有诊断由历史记录保留")
    if performance not in PERFORMANCES:
        raise PoliticsError(f"无效作答表现：{performance}")
    if attempt_type not in ATTEMPT_TYPES:
        raise PoliticsError(f"无效 attempt_type：{attempt_type}")
    if performance == "确定做对" and attempt_type != "redo":
        raise PoliticsError("确定做对只记录已入库题的重做；首次确定做对不入库")
    question_text = str(record.get("question_text") or "").strip()
    analysis = str(record.get("analysis") or "").strip()
    event_context = str(record.get("event_context") or "").strip()
    if mock and attempt_type == "initial" and not question_text:
        raise PoliticsError("模拟题首次入库必须保存完整题干和选项 question_text")
    if mock and performance != "确定做对" and not analysis:
        raise PoliticsError("模拟题必须保存答案依据、确认错因证据及识别信号 analysis")
    if mock and subject == "时政" and attempt_type == "initial" and not event_context:
        raise PoliticsError("时政题必须明确对应事件、时间、主体、所考事实或理论联系及核验来源 event_context")
    raw_qno = record.get("question_no")
    if isinstance(raw_qno, (bool, float)):
        raise PoliticsError(f"question_no 必须为正整数：{raw_qno}")
    try:
        question_no = int(raw_qno)
    except (TypeError, ValueError) as exc:
        raise PoliticsError(f"question_no 必须为正整数：{raw_qno}") from exc
    if question_no <= 0:
        raise PoliticsError(f"question_no 必须为正整数：{question_no}")
    validate_answer_pattern(qtype, performance, my_answer, correct_answer)
    redo_status = clean(record.get("redo_status"))
    if attempt_type == "initial":
        if redo_status and redo_status != "未重做":
            raise PoliticsError("initial 记录的 redo_status 只能为空或未重做")
        redo_status = "未重做"
    else:
        if redo_status not in {"重做已对", "重做仍错"}:
            raise PoliticsError("redo 记录必须提供重做已对或重做仍错")
        expected_status = "重做仍错" if performance in WRONG_PERFORMANCES else "重做已对"
        if redo_status != expected_status:
            raise PoliticsError(f"作答表现要求 redo_status={expected_status}")
    evidence = record.get("evidence_paths")
    if isinstance(evidence, list):
        evidence_paths = ";".join(str(item).strip() for item in evidence if str(item or "").strip())
    else:
        evidence_paths = str(evidence or "").strip()
    if not evidence_paths:
        raise PoliticsError("记录缺少 evidence_paths")
    timestamp = clean(record.get("timestamp")) or f"{seen_date}T00:00:00"
    parse_iso_timestamp(timestamp)
    identity = (
        ("模拟题", source_version, source, paper_no, qtype, question_no)
        if mock else (
            source_version,
            source,
            subject,
            source_chapter,
            qtype,
            question_no,
        )
    )
    question_id = "|".join(id_component(value) for value in identity)
    attempt_id = "|".join(
        id_component(value) for value in (batch_id, question_id, attempt_type)
    )
    return {
        "batch_id": batch_id,
        "source_version": source_version,
        "source": source,
        "source_kind": source_kind,
        "paper_no": paper_no,
        "question_text": question_text,
        "analysis": analysis,
        "event_context": event_context,
        "subject": subject,
        "source_chapter": source_chapter,
        "qtype": qtype,
        "question_no": str(question_no),
        "mapped_unit": mapped_unit,
        "confirmed_concept": confirmed_concept,
        "root_cause": root_cause,
        "performance": performance,
        "my_answer": normalize_answer(my_answer),
        "correct_answer": normalize_answer(correct_answer),
        "lesson": lesson,
        "seen_date": seen_date,
        "timestamp": timestamp,
        "attempt_type": attempt_type,
        "redo_status": redo_status,
        "evidence_paths": evidence_paths,
        "question_id": question_id,
        "attempt_id": attempt_id,
    }


def load_jsonl(path: Path) -> list[dict]:
    records: list[dict] = []
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise PoliticsError(f"JSONL 第 {line_number} 行无效：{exc}") from exc
                if not isinstance(value, dict):
                    raise PoliticsError(f"JSONL 第 {line_number} 行必须是对象")
                try:
                    records.append(normalize_record(value))
                except PoliticsError as exc:
                    raise PoliticsError(f"JSONL 第 {line_number} 行：{exc}") from exc
    except OSError as exc:
        raise PoliticsError(f"无法读取 JSONL：{path}：{exc}") from exc
    if not records:
        raise PoliticsError("JSONL 中没有可写入记录")
    return records


def _ts_sort_key(ts_str: str, local_tz=None) -> datetime:
    dt = parse_iso_timestamp(ts_str)
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc)
    tz = local_tz if local_tz is not None else _local_tz()
    return dt.replace(tzinfo=tz).astimezone(timezone.utc)


def cmd_upsert(args: argparse.Namespace) -> int:
    _ensure_paths()
    records = load_jsonl(Path(args.input))
    tz = _local_tz()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
        question_by_id = {row["question_id"]: row for row in questions}
        if len(question_by_id) != len(questions):
            raise PoliticsError("questions.csv 存在重复 question_id，请先运行 validate 并修复")
        attempt_ids = {row["attempt_id"] for row in attempts}
        latest_ts_by_qid: dict[str, datetime] = {}
        for a_row in attempts:
            try:
                ts_dt = _ts_sort_key(a_row["timestamp"], local_tz=tz)
            except PoliticsError:
                continue
            qid = a_row["question_id"]
            if qid not in latest_ts_by_qid or ts_dt > latest_ts_by_qid[qid]:
                latest_ts_by_qid[qid] = ts_dt
        new_attempts = 0
        created = 0
        updated = 0
        skipped = 0
        for record in records:
            if record["attempt_id"] in attempt_ids:
                skipped += 1
                continue
            existing = question_by_id.get(record["question_id"])
            if record["attempt_type"] == "redo" and existing is None:
                raise PoliticsError(f"重做找不到原题：{record['question_id']}")
            if existing:
                rec_ts = _ts_sort_key(record["timestamp"], local_tz=tz)
                if record["seen_date"] < existing["last_seen"]:
                    raise PoliticsError("历史作答日期早于当前最新状态，拒绝倒序覆盖；请按时间先后补录或单独核实")
                if existing["last_redo_date"] and record["seen_date"] < existing["last_redo_date"]:
                    raise PoliticsError("历史作答日期早于最近重做日期，拒绝倒序覆盖；请按时间先后补录或单独核实")
                prev_ts = latest_ts_by_qid.get(record["question_id"])
                if prev_ts is not None and rec_ts < prev_ts:
                    raise PoliticsError("历史作答时间早于同日已有记录，拒绝倒序覆盖；请按时间先后补录或单独核实")
            if existing and record["attempt_type"] != "redo":
                raise PoliticsError("该题已存在；确认是新一次作答后请使用 attempt_type=redo 并标明 redo_status，同批重试请沿用原 batch_id")
            if record["source_kind"] == "模拟题" and existing:
                if record["subject"] == "时政" and not (record["event_context"] or existing["event_context"]):
                    raise PoliticsError("时政题重做仍需保留已核实的对应事件")
            attempt_ids.add(record["attempt_id"])
            rec_ts_val = _ts_sort_key(record["timestamp"], local_tz=tz)
            if record["question_id"] not in latest_ts_by_qid or rec_ts_val > latest_ts_by_qid[record["question_id"]]:
                latest_ts_by_qid[record["question_id"]] = rec_ts_val
            attempts.append(
                {
                    "attempt_id": record["attempt_id"],
                    "timestamp": record["timestamp"],
                    "batch_id": record["batch_id"],
                    "question_id": record["question_id"],
                    "attempt_type": record["attempt_type"],
                    "performance": record["performance"],
                    "my_answer": record["my_answer"],
                    "correct_answer": record["correct_answer"],
                    "root_cause": record["root_cause"],
                    "evidence_paths": record["evidence_paths"],
                    "lesson": record["lesson"],
                    "analysis": record["analysis"],
                    "event_context": record["event_context"] or (existing["event_context"] if existing else ""),
                }
            )
            new_attempts += 1
            wrong_increment = 1 if record["performance"] in WRONG_PERFORMANCES else 0
            if existing is None:
                row = {
                    "question_id": record["question_id"],
                    "source_version": record["source_version"],
                    "source": record["source"],
                    "source_kind": record["source_kind"],
                    "paper_no": record["paper_no"],
                    "question_text": record["question_text"],
                    "analysis": record["analysis"],
                    "event_context": record["event_context"],
                    "subject": record["subject"],
                    "source_chapter": record["source_chapter"],
                    "qtype": record["qtype"],
                    "question_no": record["question_no"],
                    "mapped_unit": record["mapped_unit"],
                    "confirmed_concept": record["confirmed_concept"],
                    "root_cause": record["root_cause"],
                    "performance": record["performance"],
                    "my_answer": record["my_answer"],
                    "correct_answer": record["correct_answer"],
                    "lesson": record["lesson"],
                    "first_seen": record["seen_date"],
                    "last_seen": record["seen_date"],
                    "attempt_count": "1",
                    "wrong_count": str(wrong_increment),
                    "redo_status": record["redo_status"],
                    "last_redo_date": record["seen_date"] if record["attempt_type"] == "redo" else "",
                    "evidence_paths": record["evidence_paths"],
                }
                questions.append(row)
                question_by_id[record["question_id"]] = row
                created += 1
            else:
                existing.update(
                    {
                        "mapped_unit": record["mapped_unit"],
                        "subject": record["subject"],
                        "source_chapter": record["source_chapter"],
                        "confirmed_concept": record["confirmed_concept"],
                        "root_cause": record["root_cause"] or existing["root_cause"],
                        "performance": record["performance"],
                        "my_answer": record["my_answer"],
                        "correct_answer": record["correct_answer"],
                        "lesson": record["lesson"] or existing["lesson"],
                        "question_text": record["question_text"] or existing["question_text"],
                        "analysis": record["analysis"] or existing["analysis"],
                        "event_context": record["event_context"] or existing["event_context"],
                        "first_seen": min(existing["first_seen"], record["seen_date"]),
                        "last_seen": max(existing["last_seen"], record["seen_date"]),
                        "attempt_count": str(int(existing["attempt_count"]) + 1),
                        "wrong_count": str(int(existing["wrong_count"]) + wrong_increment),
                        "redo_status": record["redo_status"]
                        if record["attempt_type"] == "redo"
                        else existing["redo_status"],
                        "last_redo_date": record["seen_date"]
                        if record["attempt_type"] == "redo"
                        else existing["last_redo_date"],
                        "evidence_paths": record["evidence_paths"],
                    }
                )
                updated += 1
        if new_attempts:
            write_two_csv_atomic(questions, attempts)
    print(
        f"UPSERT: created={created} updated={updated} "
        f"new_attempts={new_attempts} skipped_idempotent={skipped}"
    )
    return 0


def int_field(row: dict[str, str], field: str, errors: list[str], label: str) -> int:
    try:
        value = int(row.get(field, ""))
    except ValueError:
        errors.append(f"{label}: {field} 不是整数")
        return 0
    if value < 0:
        errors.append(f"{label}: {field} 不能为负数")
    return value


def cmd_validate(args: argparse.Namespace) -> int:
    _ensure_paths()
    scope = getattr(args, "scope", "all")
    errors: list[str] = []
    warnings: list[str] = []
    for directory in (DATA_ROOT, DATA_DIR, INBOX_DIR, PROCESSED_DIR):
        if not directory.exists():
            errors.append(f"缺少目录：{directory}")
    try:
        config = load_config()
    except PoliticsError as exc:
        errors.append(str(exc))
        config = DEFAULT_CONFIG
    if not str(config.get("batch_chapter_basis", "")).strip():
        errors.append("config.json: batch_chapter_basis 不能为空")
    questions_read_ok = False
    try:
        questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        questions_read_ok = True
    except PoliticsError as exc:
        errors.append(str(exc))
        questions = []
    attempts_read_ok = False
    try:
        attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
        attempts_read_ok = True
    except PoliticsError as exc:
        errors.append(str(exc))
        attempts = []
    try:
        map_rows = read_csv_strict(MAP_PATH, MAP_FIELDS)
    except PoliticsError as exc:
        errors.append(str(exc))
        map_rows = []
    question_ids: set[str] = set()
    question_counts: list[tuple[str, str, int, int]] = []
    for index, row in enumerate(questions, start=2):
        label = f"questions.csv 第 {index} 行"
        qid = row.get("question_id", "")
        if not qid:
            errors.append(f"{label}: 缺少 question_id")
        elif qid in question_ids:
            errors.append(f"{label}: question_id 重复：{qid}")
        question_ids.add(qid)
        if row.get("subject") not in SUBJECTS:
            errors.append(f"{label}: 无效科目 {row.get('subject')}")
        if row.get("qtype") not in QTYPES:
            errors.append(f"{label}: 无效题型 {row.get('qtype')}")
        if row.get("source_kind") not in VALID_SOURCE_KINDS:
            errors.append(f"{label}: 无效题源类型")
        if row.get("source_kind") == "模拟题":
            try:
                validate_mock_location(row["subject"], row["mapped_unit"])
            except PoliticsError as exc:
                errors.append(f"{label}: {exc}")
            identity = ("模拟题", row["source_version"], row["source"], row["paper_no"], row["qtype"], row["question_no"])
            if qid != "|".join(id_component(value) for value in identity):
                errors.append(f"{label}: 模拟题标识与套卷信息不一致")
            if not row["paper_no"] or not row["question_text"] or not row["analysis"] or not re.search(r"(?:19|20)\d{2}", row["source_version"]):
                errors.append(f"{label}: 模拟题缺少年份、卷次、完整原题或关键复盘")
            if row["subject"] == "时政" and not row["event_context"]:
                errors.append(f"{label}: 时政题缺少已核实的对应事件")
        if row.get("root_cause") not in ROOT_CAUSES and not (row.get("performance") == "确定做对" and not row.get("root_cause")):
            errors.append(f"{label}: 无效根因 {row.get('root_cause')}")
        if row.get("performance") not in PERFORMANCES:
            errors.append(f"{label}: 无效作答表现 {row.get('performance')}")
        if row.get("redo_status") not in REDO_STATUSES:
            errors.append(f"{label}: 无效重做状态 {row.get('redo_status')}")
        attempts_count = int_field(row, "attempt_count", errors, label)
        wrong_count = int_field(row, "wrong_count", errors, label)
        if wrong_count > attempts_count:
            errors.append(f"{label}: wrong_count 大于 attempt_count")
        if qid:
            question_counts.append((label, qid, attempts_count, wrong_count))
        for field in ("first_seen", "last_seen"):
            try:
                parse_iso_date(row.get(field, ""), field)
            except PoliticsError as exc:
                errors.append(f"{label}: {exc}")
    attempt_ids: set[str] = set()
    actual_attempts_by_qid: Counter[str] = Counter()
    actual_wrongs_by_qid: Counter[str] = Counter()
    for index, row in enumerate(attempts, start=2):
        label = f"attempts.csv 第 {index} 行"
        aid = row.get("attempt_id", "")
        if not aid:
            errors.append(f"{label}: 缺少 attempt_id")
        elif aid in attempt_ids:
            errors.append(f"{label}: attempt_id 重复：{aid}")
        attempt_ids.add(aid)
        aqid = row.get("question_id", "")
        if aqid not in question_ids:
            errors.append(f"{label}: 找不到 question_id {aqid}")
        else:
            actual_attempts_by_qid[aqid] += 1
            if row.get("performance") in WRONG_PERFORMANCES:
                actual_wrongs_by_qid[aqid] += 1
        if row.get("attempt_type") not in ATTEMPT_TYPES:
            errors.append(f"{label}: 无效 attempt_type {row.get('attempt_type')}")
        if row.get("root_cause") not in ROOT_CAUSES and not (row.get("performance") == "确定做对" and not row.get("root_cause")):
            errors.append(f"{label}: 无效根因 {row.get('root_cause')}")
        if row.get("performance") not in PERFORMANCES:
            errors.append(f"{label}: 无效作答表现 {row.get('performance')}")
        # Pure-local mode: summary eligibility is derived dynamically by export-summary.
        try:
            parse_iso_timestamp(row.get("timestamp", ""))
        except PoliticsError as exc:
            errors.append(f"{label}: {exc}")
    if questions_read_ok and attempts_read_ok:
        for label, qid, recorded_attempts, recorded_wrongs in question_counts:
            actual_attempts = actual_attempts_by_qid.get(qid, 0)
            actual_wrongs = actual_wrongs_by_qid.get(qid, 0)
            if recorded_attempts != actual_attempts:
                errors.append(
                    f"{label}: attempt_count={recorded_attempts} 与 attempts.csv 实际作答数 {actual_attempts} 不一致"
                )
            if recorded_wrongs != actual_wrongs:
                errors.append(
                    f"{label}: wrong_count={recorded_wrongs} 与 attempts.csv 实际错误数 {actual_wrongs} 不一致"
                )
    for index, row in enumerate(map_rows, start=2):
        label = f"chapter-map.csv 第 {index} 行"
        if row.get("subject") not in config.get("mapping_subjects", []):
            errors.append(f"{label}: 科目不在 mapping_subjects 中")
        if row.get("qtype") not in QTYPES:
            errors.append(f"{label}: 无效题型")
        try:
            if int(row.get("question_no", "0")) <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"{label}: 无效题号")
        if not row.get("mapped_chapter") or not row.get("mapped_unit"):
            errors.append(f"{label}: 缺少章节或复习单元")
        if not row.get("source_file") or not row.get("source_page"):
            errors.append(f"{label}: 缺少 PDF 来源文件或页码")
        if not row.get("source_sha256") or not row.get("source_manifest_sha256"):
            errors.append(f"{label}: 缺少 PDF 来源哈希")
    if config.get("mapping_source_csv") and config.get("mapping_pdf_files"):
        try:
            source_csv = Path(config["mapping_source_csv"])
            expected_map, _manifest_hash = compile_map(config, source_csv)
            if map_rows and map_rows != expected_map:
                errors.append("chapter-map.csv 与当前映射源不一致，请运行 build-map")
        except PoliticsError as exc:
            errors.append(f"映射源无效：{exc}")
    if scope == "all" and INBOX_DIR.exists():
        def validate_batch_images(batch: Path, label: str) -> None:
            for item in batch.iterdir():
                if item.is_file() and item.suffix.lower() not in IMAGE_EXTENSIONS:
                    warnings.append(f"{label} 中存在非图片文件：{item.name}")

        for entry in sorted(INBOX_DIR.iterdir()):
            if not entry.is_dir():
                warnings.append(f"inbox 根目录中的文件不会被当作批次处理：{entry.name}")
                continue
            if entry.name == "模拟题错题":
                for child in entry.rglob("*"):
                    if child.is_symlink():
                        errors.append(f"模拟题目录不接受外部链接：{child}")
                    elif child.is_file() and child.suffix.lower() not in IMAGE_EXTENSIONS:
                        warnings.append(f"模拟题目录存在非图片文件：{child.name}")
                continue
            parts = entry.name.split("_", 2)
            if len(parts) == 3:
                batch_date, subject, core_case_chapter = parts
                try:
                    parse_iso_date(batch_date, "批次日期")
                except PoliticsError as exc:
                    errors.append(f"{entry.name}: {exc}")
                if subject not in SUBJECTS:
                    errors.append(f"{entry.name}: 无效科目 {subject}")
                if not clean(core_case_chapter):
                    errors.append(f"{entry.name}: 缺少章节名")
                validate_batch_images(entry, entry.name)
                continue

            group_match = re.fullmatch(
                rf"({'|'.join(map(re.escape, SUBJECTS))})[ _-]+(.+)", entry.name
            )
            if not group_match:
                errors.append(f"章节目录或批次目录命名无效：{entry.name}")
                continue
            subject, core_case_chapter = group_match.groups()
            if not clean(core_case_chapter):
                errors.append(f"{entry.name}: 缺少章节名")
                continue
            loose_images = 0
            for child in sorted(entry.iterdir()):
                if not child.is_dir():
                    if child.suffix.lower() in IMAGE_EXTENSIONS:
                        loose_images += 1
                    else:
                        warnings.append(f"{entry.name} 中存在非图片文件：{child.name}")
                    continue
                batch_date = child.name.split("_", 1)[0]
                try:
                    parse_iso_date(batch_date, "批次日期")
                except PoliticsError as exc:
                    errors.append(f"{entry.name}\\{child.name}: {exc}")
                    continue
                validate_batch_images(child, f"{entry.name}\\{child.name}")
            if loose_images:
                warnings.append(
                    f"{entry.name}: {loose_images} 个未标日期图片将按实际处理日期组成批次"
                )
    if errors:
        print("INVALID")
        for item in errors:
            print(f"  ERROR: {item}")
        for item in warnings:
            print(f"  WARNING: {item}")
        return 1
    print(
        f"VALID: questions={len(questions)} attempts={len(attempts)} "
        f"map_rows={len(map_rows)}"
    )
    for item in warnings:
        print(f"  WARNING: {item}")
    return 0


def distribution(rows: list[dict[str, str]], field: str) -> str:
    counts = Counter(row.get(field, "") or "未填写" for row in rows)
    return "、".join(f"{key}×{value}" for key, value in counts.most_common()) or "无"


def attempt_date(row: dict[str, str], local_tz=None) -> date:
    dt = parse_iso_timestamp(row["timestamp"])
    if dt.tzinfo is not None:
        tz = local_tz if local_tz is not None else _local_tz()
        return dt.astimezone(tz).date()
    return dt.date()


def print_attempt_summary(label: str, rows: list[dict[str, str]], question_by_id: dict[str, dict[str, str]]) -> None:
    subjects = []
    for row in rows:
        question = question_by_id.get(row["question_id"], {})
        enriched = dict(row)
        enriched["subject"] = question.get("subject", "未知")
        subjects.append(enriched)
    print(f"{label}：{len(rows)} 次")
    print(f"  根因（错题及不确定题）：{distribution([r for r in rows if r['performance'] != '确定做对'], 'root_cause')}")
    print(f"  作答表现：{distribution(rows, 'performance')}")
    print(f"  科目：{distribution(subjects, 'subject')}")


def cmd_stats(args: argparse.Namespace) -> int:
    _ensure_paths()
    attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
    questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
    question_by_id = {row["question_id"]: row for row in questions}
    if args.week:
        tz = _local_tz()
        today = _utc_now().astimezone(tz).date()
        monday = today - timedelta(days=today.weekday())
        this_week = [row for row in attempts if attempt_date(row, local_tz=tz) >= monday]
        last_week = [
            row
            for row in attempts
            if monday - timedelta(days=7) <= attempt_date(row, local_tz=tz) < monday
        ]
        print_attempt_summary("本周", this_week, question_by_id)
        print_attempt_summary("上周", last_week, question_by_id)
    else:
        print_attempt_summary("全部", attempts, question_by_id)
    return 0


def cmd_weak(args: argparse.Namespace) -> int:
    _ensure_paths()
    if args.top <= 0:
        raise PoliticsError("--top 必须大于 0")
    questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
    if args.by in {"root-cause", "performance"}:
        attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
        field = "root_cause" if args.by == "root-cause" else "performance"
        groups_a: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in attempts:
            if args.by == "root-cause" and row.get("performance") == "确定做对" and not row.get("root_cause"):
                continue
            groups_a[row.get(field, "") or "未填写"].append(row)
        ranked = []
        for key, rows in groups_a.items():
            wrongs_by_q: Counter[str] = Counter(
                r["question_id"] for r in rows if r.get("performance") in WRONG_PERFORMANCES
            )
            wrongs = sum(wrongs_by_q.values())
            repeat_wrong = sum(1 for cnt in wrongs_by_q.values() if cnt >= 2)
            distinct_qs = len({r["question_id"] for r in rows})
            ranked.append((wrongs, repeat_wrong, len(rows), key, distinct_qs))
        ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))
        for wrongs, repeat_wrong, total_att, key, distinct_qs in ranked[: args.top]:
            print(
                f"{key}: 题目 {distinct_qs}，错误次数 {wrongs}，"
                f"重复错题 {repeat_wrong}，总作答 {total_att}"
            )
        if not ranked:
            print("暂无记录")
        return 0
    field = {
        "concept": "confirmed_concept",
        "mapped-unit": "mapped_unit",
    }[args.by]
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in questions:
        groups[row.get(field, "") or "未填写"].append(row)
    ranked = []
    for key, rows in groups.items():
        wrongs = sum(int(row["wrong_count"]) for row in rows)
        attempts = sum(int(row["attempt_count"]) for row in rows)
        repeat_wrong = sum(1 for row in rows if int(row["wrong_count"]) >= 2)
        ranked.append((wrongs, repeat_wrong, attempts, key, rows))
    ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))
    for wrongs, repeat_wrong, attempts, key, rows in ranked[: args.top]:
        print(
            f"{key}: 题目 {len(rows)}，错误次数 {wrongs}，"
            f"重复错题 {repeat_wrong}，总作答 {attempts}"
        )
    if not ranked:
        print("暂无记录")
    return 0


def cmd_confusions(_args: argparse.Namespace) -> int:
    _ensure_paths()
    rows = [
        row
        for row in read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        if row["root_cause"] == "概念混淆"
    ]
    for row in rows:
        print(
            f"{row['question_id']} | {row['confirmed_concept']} | "
            f"{row['mapped_unit']} | {row['lesson']}"
        )
    if not rows:
        print("暂无已确认的概念混淆题")
    return 0


def cmd_redo_list(args: argparse.Namespace) -> int:
    _ensure_paths()
    if args.top <= 0:
        raise PoliticsError("--top 必须大于 0")
    rows = [
        row
        for row in read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        if row["redo_status"] in {"未重做", "重做仍错"} or row["performance"] in {"蒙对", "犹豫后对"}
    ]
    rows.sort(
        key=lambda row: (
            -int(row["wrong_count"]),
            -int(row["attempt_count"]),
            row["last_seen"],
            row["question_id"],
        )
    )
    for row in rows[: args.top]:
        print(
            f"{row['question_id']} | {row['redo_status']} | "
            f"错误 {row['wrong_count']} 次 | {row['confirmed_concept']}"
        )
    if not rows:
        print("暂无待重做题")
    return 0


def cmd_update_redo(args: argparse.Namespace) -> int:
    _ensure_paths()
    redo_date = args.date or _today_local().isoformat()
    parse_iso_date(redo_date, "redo date")
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        target = None
        for row in questions:
            if row["question_id"] == args.question_id:
                target = row
                break
        if target is None:
            raise PoliticsError(f"找不到题目标识：{args.question_id}")
        if target["source_kind"] == "模拟题":
            raise PoliticsError("模拟题重做请使用已确认的 redo JSONL 执行 upsert，以保留本次作答和总结状态")
        if redo_date < target["last_seen"]:
            raise PoliticsError(f"重做日期 {redo_date} 早于当前最新记录日期 {target['last_seen']}，拒绝倒序覆盖")
        if target["last_redo_date"] and redo_date < target["last_redo_date"]:
            raise PoliticsError(f"重做日期 {redo_date} 早于最近重做日期 {target['last_redo_date']}，拒绝倒序覆盖")
        target["redo_status"] = args.status
        target["last_redo_date"] = redo_date
        write_single_csv_atomic(QUESTIONS_PATH, questions, QUESTIONS_FIELDS)
    print(f"已更新：{args.question_id} -> {args.status} ({redo_date})")
    if args.status == "重做仍错":
        print(
            "提示：update-redo 仅更新重做状态，未记录重做作答证据与教训，因此不会进入 export-summary 总结。"
            "如需收录到 summary.md，请提交包含 batch_id、my_answer、performance、root_cause、lesson、evidence_paths "
            "的已确认 redo JSONL 并执行 upsert（attempt_type=redo）。"
        )
    return 0


def cmd_export_summary(args: argparse.Namespace) -> int:
    """Export a pure-local Markdown mistake summary grouped by subject."""
    _ensure_paths()
    questions = {q["question_id"]: q for q in read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)}
    attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
    grouped: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    latest_wrong_redo_date: dict[str, str] = {}
    for attempt in attempts:
        if attempt["performance"] not in WRONG_PERFORMANCES:
            continue
        q = questions.get(attempt["question_id"])
        if q is None:
            continue
        if q["source_kind"] == "模拟题" or attempt["attempt_type"] == "redo":
            grouped[q["subject"]].append((q, attempt))
            if attempt["attempt_type"] == "redo":
                att_d = attempt["timestamp"][:10]
                qid = attempt["question_id"]
                if qid not in latest_wrong_redo_date or att_d > latest_wrong_redo_date[qid]:
                    latest_wrong_redo_date[qid] = att_d
    status_only_redo = [
        q for q in questions.values()
        if q["source_kind"] != "模拟题"
        and q["redo_status"] == "重做仍错"
        and (
            q["question_id"] not in latest_wrong_redo_date
            or (q["last_redo_date"] and q["last_redo_date"] > latest_wrong_redo_date[q["question_id"]])
        )
    ]
    lines = [
        "# 考研政治错题一句话教训总结",
        "",
        "收录规则：模拟题首次或重做出错均收录；习题集仅收录重做仍错。做对（含蒙对、犹豫后对）不收录。",
        "",
    ]
    total = 0
    for subj in SUBJECTS:
        items = grouped.get(subj, [])
        if not items:
            continue
        lines.append(f"## {subj}")
        lines.append("")
        for q, attempt in items:
            lesson = attempt.get("lesson") or q.get("lesson") or ""
            label = (
                f"{q['source_version']} {q['source']} {q['paper_no']} · {q['qtype']}第{q['question_no']}题"
                if q["source_kind"] == "模拟题"
                else f"{q['source']} · {q['subject']}第{q['question_no']}题"
            )
            lines.append(f"### {label}（{q['confirmed_concept']}）")
            lines.append("")
            lines.append(f"**{lesson}**")
            lines.append("")
            total += 1
    if total == 0:
        lines.append("当前暂无符合收录条件的错题教训。")
        lines.append("")
    if status_only_redo:
        lines.append("## 待补录重做证据（未计入总结）")
        lines.append("")
        lines.append("以下习题集题目仅通过 `update-redo` 标为“重做仍错”，缺少 `attempt_type=redo` 的作答证据，未计入正式总结（请补交 `batch_id`、`my_answer`、`performance`、`root_cause`、`lesson`、`evidence_paths`）：")
        lines.append("")
        for q in sorted(status_only_redo, key=lambda item: item["question_id"]):
            lines.append(f"- `{q['question_id']}`（{q['confirmed_concept']}）")
        lines.append("")
    out_path = Path(args.output) if args.output else (DATA_DIR / "summary.md")
    _atomic_write_text(out_path, "\n".join(lines), encoding="utf-8")
    print(f"EXPORT_SUMMARY: items={total} status_only_redo={len(status_only_redo)} path={out_path}")
    return 0


def mock_folder(value: str) -> Path:
    _ensure_paths()
    folder = Path(value).resolve()
    root = (INBOX_DIR / "模拟题错题").resolve()
    if not folder.is_relative_to(root) or not folder.is_dir():
        raise PoliticsError(f"照片目录必须在 {root} 内")
    return folder


def mock_batch_id(manifest: dict) -> str:
    frozen = {key: manifest[key] for key in ("seen_date", "source_version", "source", "paper_no", "folder", "files")}
    digest = hashlib.sha256(json.dumps(frozen, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    return f"{manifest['seen_date']}_模拟题_{digest}"


def cmd_freeze_mock(args: argparse.Namespace) -> int:
    _ensure_paths()
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        folder = mock_folder(args.folder)
        seen_date = args.date or _today_local().isoformat()
        parse_iso_date(seen_date)
        if not re.search(r"(?:19|20)\d{2}", args.source_version):
            raise PoliticsError("资料版本必须包含经确认的四位年份")
        files = []
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
                if path.resolve().parent != folder:
                    raise PoliticsError("照片不能通过链接指向本批目录之外")
                files.append({"name": path.name, "sha256": sha256_file(path)})
        if not files:
            raise PoliticsError("指定目录没有可冻结的照片")
        manifest = {
            "seen_date": seen_date, "source_version": required(vars(args), "source_version"),
            "source": required(vars(args), "source"), "paper_no": required(vars(args), "paper_no"),
            "folder": str(folder), "files": files,
        }
        manifest.update(batch_id=mock_batch_id(manifest), items=[], confirmed_complete=False)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def cmd_archive_mock(args: argparse.Namespace) -> int:
    _ensure_paths()
    try:
        manifest = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PoliticsError(f"无法读取冻结清单：{exc}") from exc
    if not isinstance(manifest, dict):
        raise PoliticsError("冻结清单必须是对象")
    if manifest.get("confirmed_complete") is not True or not manifest.get("items"):
        raise PoliticsError("整组尚未确认解决，不能归档")
    if not isinstance(manifest["items"], list) or not all(isinstance(item, dict) for item in manifest["items"]):
        raise PoliticsError("清点项必须是对象列表")
    if not isinstance(manifest.get("folder"), str) or not manifest["folder"].strip():
        raise PoliticsError("冻结清单缺少照片目录")
    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        folder = mock_folder(manifest["folder"])
        batch_id = required(manifest, "batch_id")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}_模拟题_[a-f0-9]{12}", batch_id):
            raise PoliticsError("无效模拟题批次标识")
        destination = (PROCESSED_DIR / batch_id).resolve()
        if destination.parent != PROCESSED_DIR.resolve():
            raise PoliticsError("归档路径超出 processed")
        files = manifest.get("files", [])
        if not isinstance(files, list) or not all(isinstance(f, dict) and isinstance(f.get("name"), str) and re.fullmatch(r"[a-f0-9]{64}", str(f.get("sha256", ""))) for f in files):
            raise PoliticsError("照片清单必须包含文件名和 SHA-256")
        for field in ("seen_date", "source_version", "source", "paper_no"):
            required(manifest, field)
        if batch_id != mock_batch_id(manifest):
            raise PoliticsError("冻结日期、套卷或照片清单发生变化，不能沿用原批次归档")
        names = {entry["name"] for entry in files}
        if not files or len(names) != len(files):
            raise PoliticsError("冻结照片清单为空或重复")
        for name in names:
            if Path(name).name != name or (folder / name).resolve().parent != folder or (destination / name).resolve().parent != destination:
                raise PoliticsError("冻结照片名称不能包含路径或外部链接")
        questions = read_csv_strict(QUESTIONS_PATH, QUESTIONS_FIELDS)
        attempts = read_csv_strict(ATTEMPTS_PATH, ATTEMPTS_FIELDS)
        by_id = {q["question_id"]: q for q in questions}
        saved = {a["question_id"] for a in attempts if a["batch_id"] == batch_id}
        covered = set()
        for item in manifest["items"]:
            if not isinstance(item.get("files"), list) or not all(isinstance(name, str) for name in item["files"]):
                raise PoliticsError("处理项 files 必须是冻结照片文件名列表")
            item_names = set(item.get("files", []))
            if item.get("confirmed") is not True or not item_names or not item_names <= names:
                raise PoliticsError("存在未确认的题目或未绑定冻结照片的处理项")
            covered |= item_names
            if item.get("resolution") == "excluded" and clean(item.get("reason")):
                continue
            q = by_id.get(item.get("question_id"))
            if item.get("resolution") != "saved" or item.get("question_id") not in saved or q is None:
                raise PoliticsError("存在本批尚未保存的题目，不能归档")
            if any(q[key] != manifest[key] for key in ("source_version", "source", "paper_no")) or q["source_kind"] != "模拟题":
                raise PoliticsError("题目的套卷信息与冻结批次不一致")
        if covered != names:
            raise PoliticsError("仍有冻结照片未完成题目清点，不能归档")
        marker = destination / "batch.json"
        if destination.exists():
            if marker.exists() and json.loads(marker.read_text(encoding="utf-8")) == manifest and all((destination / f["name"]).is_file() and sha256_file(destination / f["name"]) == f["sha256"] for f in files):
                print(f"已归档，无需重复移动：{destination}")
                return 0
            raise PoliticsError("归档目录已存在但未核验一致，不覆盖")
        for entry in files:
            path = folder / entry["name"]
            if not path.is_file() or sha256_file(path) != entry["sha256"]:
                raise PoliticsError(f"冻结照片缺失或发生变化：{entry['name']}")
        data_root_resolved = DATA_ROOT.resolve()
        replacements = {(folder / name).resolve(): (destination / name).resolve() for name in names}
        for row in questions + attempts:
            rewritten: list[str] = []
            for raw_p in row["evidence_paths"].split(";"):
                stripped = raw_p.strip()
                if not stripped:
                    rewritten.append(raw_p)
                    continue
                cand = Path(stripped)
                resolved = cand.resolve() if cand.is_absolute() else (data_root_resolved / cand).resolve()
                target = replacements.get(resolved)
                if target is None:
                    rewritten.append(raw_p)
                elif not cand.is_absolute():
                    try:
                        rewritten.append(target.relative_to(data_root_resolved).as_posix())
                    except ValueError:
                        rewritten.append(str(target))
                else:
                    rewritten.append(str(target))
            row["evidence_paths"] = ";".join(rewritten)
        destination.mkdir()
        moved = []
        try:
            for entry in files:
                name = entry["name"]
                shutil.move(str(folder / name), str(destination / name))
                moved.append(name)
            _atomic_write_text(marker, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            write_two_csv_atomic(questions, attempts)
        except Exception:
            for name in reversed(moved):
                shutil.move(str(destination / name), str(folder / name))
            marker.unlink(missing_ok=True)
            destination.rmdir()
            raise
    print(f"已归档 {len(files)} 张照片：{destination}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="考研政治错题数据与统计工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="初始化外部数据目录").set_defaults(func=cmd_init)
    validate = sub.add_parser("validate", help="验证配置、CSV、映射和 inbox")
    validate.add_argument(
        "--scope",
        choices=["all", "data"],
        default="all",
        help="校验范围：all（默认，含 inbox）或 data（仅配置、CSV 与章节映射）",
    )
    validate.set_defaults(func=cmd_validate)

    build = sub.add_parser("build-map", help="从已核对的 PDF 结构化转录生成章节级映射")
    build.add_argument("--source", help="覆盖 config.json 中的 chapter-source.csv 路径")
    build.set_defaults(func=cmd_build_map)

    lookup = sub.add_parser("lookup", help="按教材/辅导书章节查询复习单元候选")
    lookup.add_argument("--subject", required=True, choices=SUBJECTS)
    lookup.add_argument("--chapter", required=True, help="批次文件夹中的章节名")
    lookup.add_argument("--qtype", required=True, choices=QTYPES)
    lookup.add_argument("--number", required=True, type=int)
    lookup.add_argument("--format", choices=["table", "json"], default="table")
    lookup.set_defaults(func=cmd_lookup)

    upsert = sub.add_parser("upsert", help="写入已确认的 JSONL 记录")
    upsert.add_argument("--input", required=True)
    upsert.set_defaults(func=cmd_upsert)

    stats = sub.add_parser("stats", help="统计作答、根因和表现")
    stats.add_argument("--week", action="store_true")
    stats.set_defaults(func=cmd_stats)

    weak = sub.add_parser("weak", help="按维度列出薄弱项")
    weak.add_argument(
        "--by",
        choices=["concept", "mapped-unit", "root-cause", "performance"],
        default="concept",
    )
    weak.add_argument("--top", type=int, default=5)
    weak.set_defaults(func=cmd_weak)

    sub.add_parser("confusions", help="列出概念混淆题").set_defaults(func=cmd_confusions)

    redo = sub.add_parser("redo-list", help="列出手动重做候选")
    redo.add_argument("--top", type=int, default=10)
    redo.set_defaults(func=cmd_redo_list)

    update = sub.add_parser("update-redo", help="更新题目重做状态")
    update.add_argument("--question-id", required=True)
    update.add_argument("--status", required=True, choices=["重做已对", "重做仍错"])
    update.add_argument("--date")
    update.set_defaults(func=cmd_update_redo)

    sub.add_parser("migrate-mock", help="备份并兼容扩展旧表头，准备模拟题入口").set_defaults(func=cmd_migrate)
    exp = sub.add_parser("export-summary", help="导出纯本地 Markdown 错题一句话教训总结")
    exp.add_argument("--output", help="输出 Markdown 路径（默认 data/summary.md）")
    exp.set_defaults(func=cmd_export_summary)
    freeze = sub.add_parser("freeze-mock", help="冻结一个套卷照片批次，输出清单 JSON")
    freeze.add_argument("--folder", required=True)
    freeze.add_argument("--source-version", required=True)
    freeze.add_argument("--source", required=True)
    freeze.add_argument("--paper-no", required=True)
    freeze.add_argument("--date")
    freeze.set_defaults(func=cmd_freeze_mock)
    archive = sub.add_parser("archive-mock", help="核验整组解决和本地保存后，只归档冻结照片")
    archive.add_argument("--input", required=True)
    archive.set_defaults(func=cmd_archive_mock)
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    if getattr(args, "top", 1) <= 0:
        parser.error("--top 必须大于 0")
    try:
        _ensure_paths()
        return int(args.func(args) or 0)
    except (PoliticsError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
