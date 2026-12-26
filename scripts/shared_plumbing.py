#!/usr/bin/env python3
"""Authoritative shared helpers synced into standalone skill scripts.

Individual skill directories remain zero-import and copyable outside the repo.
Run `python -B scripts/sync_shared.py --write` after editing any block below.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import sys
import tempfile
import time
from datetime import timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# === SHARED_BLOCK: profile_validation ===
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
# === END_SHARED_BLOCK: profile_validation ===


# === SHARED_BLOCK: profile_discovery ===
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
# === END_SHARED_BLOCK: profile_discovery ===


# === SHARED_BLOCK: resolve_tz ===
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
# === END_SHARED_BLOCK: resolve_tz ===


# === SHARED_BLOCK: file_lock_atomic ===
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
# === END_SHARED_BLOCK: file_lock_atomic ===
