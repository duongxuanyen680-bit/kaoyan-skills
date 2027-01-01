#!/usr/bin/env python3
"""Initialize or safely update a pure-local Kaoyan study workspace (profile.json).

Usage:
  python -B scripts/init_workspace.py --dir ../my-kaoyan-data \
      --subjects math,vocab,reading,writing,politics,major \
      --math-exam 数学一 --english-exam en1 --major-name 408 --set-default
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
ALL_SUBJECTS = ["math", "vocab", "reading", "writing", "politics", "major"]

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
VALID_MATH_EXAMS = {"数学一", "数学二", "数学三"}
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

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


def run_init(script: Path, env: dict[str, str], args: list[str] | None = None) -> None:
    merged = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("KAOYAN_") and k != "WRITING_DATA_DIR"
    }
    merged["PYTHONUTF8"] = "1"
    merged["PYTHONDONTWRITEBYTECODE"] = "1"
    merged.update(env)
    cmd = [sys.executable, "-B", "-X", "utf8", str(script), *(args or ["init"])]
    proc = subprocess.run(cmd, env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"Failed initializing via {script}:\n{proc.stdout}\n{proc.stderr}")


def _deep_merge_defaults(existing: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Preserve user-customized values while filling missing keys from defaults."""
    out = dict(existing)
    for k, v in defaults.items():
        if k not in out or out[k] is None:
            out[k] = v
        elif isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge_defaults(out[k], v)
    return out


def _ensure_dict_section(container: dict[str, Any], key: str) -> dict[str, Any]:
    val = container.get(key)
    if val is None:
        val = {}
        container[key] = val
    if not isinstance(val, dict):
        raise SystemExit(f"错误：已有 profile.json 中 {key} 字段必须是 JSON 对象，当前为 {type(val).__name__}")
    return val


def _auto_presets(math_exam: str | None, english_exam: str | None, school: str, major_name: str, ws: Path) -> dict[str, str | None]:
    def rel_if_exists(repo_rel: str) -> str | None:
        target = (REPO_ROOT / repo_rel).resolve()
        if not target.exists():
            return None
        try:
            return os.path.relpath(target, ws).replace("\\", "/")
        except ValueError:
            return target.as_posix()

    presets: dict[str, str | None] = {
        "math_index": rel_if_exists("presets/math/math2-2009-2025/question-index-2009-2025.csv") if math_exam == "数学二" else None,
        "english_notes": rel_if_exists("presets/english/english1-2009-2025") if english_exam == "en1" else None,
        "writing_templates": rel_if_exists("presets/english/writing-en1/templates-and-bank.md") if english_exam == "en1" else None,
        "politics_essay": rel_if_exists("presets/politics/essay-2027/recitation-handbook.md"),
        "major_index": rel_if_exists("presets/major/sjtu-827-mse-2015-2025/question-index-2015-2025.csv")
        if ("827" in major_name and ("交大" in school or "SJTU" in school.upper() or "上海交通" in school))
        else None,
    }
    return presets


def _is_repo_auto_preset(value: str | None, ws: Path, repo_rel: str) -> bool:
    if not value:
        return False
    raw = Path(str(value)).expanduser()
    resolved = raw.resolve() if raw.is_absolute() else (ws / raw).resolve()
    return resolved == (REPO_ROOT / repo_rel).resolve()


def _refresh_preset_field(
    merged: dict[str, Any],
    ws: Path,
    key: str,
    new_val: str | None,
    known_auto_rels: list[str],
    reason: str,
) -> None:
    presets = _ensure_dict_section(merged, "presets")
    old = presets.get(key)
    if not old or any(_is_repo_auto_preset(old, ws, rel) for rel in known_auto_rels):
        presets[key] = new_val
    elif old != new_val:
        print(f"[WARN] 保留自定义 presets.{key}={old}；{reason}后请核对是否匹配新卷种。")


def _write_active_pointer(profile_path: Path) -> Path:
    env_ptr = os.environ.get("KAOYAN_PROFILE_POINTER")
    ptr = Path(env_ptr).expanduser() if env_ptr else Path.home() / ".config/kaoyan-skills/active-profile.json"
    ptr.parent.mkdir(parents=True, exist_ok=True)
    lock_path = ptr.with_suffix(ptr.suffix + ".lock")
    with _file_lock(lock_path, timeout=5.0):
        _atomic_write_text(
            ptr,
            json.dumps({"profile_path": str(profile_path.resolve())}, ensure_ascii=False, indent=2) + "\n",
        )
    return ptr


def _resolve_ws_target(ws: Path, existing_paths: dict[str, Any], key: str, default_rel: str) -> tuple[Path, str]:
    custom = existing_paths.get(key)
    if isinstance(custom, str) and custom.strip():
        raw = Path(custom.strip()).expanduser()
        target = raw.resolve() if raw.is_absolute() else (ws / raw).resolve()
        return target, custom.strip()
    return (ws / default_rel).resolve(), default_rel


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Initialize or update a local study workspace for kaoyan-skills")
    ap.add_argument("--dir", required=True, help="Target workspace directory (recommended: outside the repo, e.g. ../my-kaoyan-data)")
    ap.add_argument(
        "--subjects",
        default=None,
        help="Comma-separated subset of: math,vocab,reading,writing,politics,major (new workspace defaults to all; updating preserves existing when omitted)",
    )
    ap.add_argument("--math-exam", help="数学一 / 数学二 / 数学三（可省略）")
    ap.add_argument("--english-exam", help="en1 / en2 / 英语一 / 英语二（可省略）")
    ap.add_argument("--major-name", default="", help="专业课名称或代码，如 408 / 经济学 / 材料科学基础")
    ap.add_argument("--school", default="", help="目标院校（统考专业课如 408 可留空）")
    ap.add_argument("--target-year", type=int, default=None, help="目标考研年份（新建默认 2027；更新时仅在显式传入时修改）")
    ap.add_argument("--exam-date", default=None, help="可选考试日期 YYYY-MM-DD（用于看板倒计时显示）")
    ap.add_argument("--timezone", default=None, help="时区（新建默认 Asia/Shanghai；更新时仅在显式传入时修改）")
    ap.add_argument("--with-dashboard", action="store_true", help="补齐默认 dashboard 与可选 integrations 配置段并提示构建命令")
    ap.add_argument("--set-default", action="store_true", help="将该 profile.json 写入活动配置指针")
    args = ap.parse_args()

    ws = Path(args.dir).expanduser().resolve()
    try:
        ws.relative_to(REPO_ROOT.resolve())
        print(f"[WARN] 目标数据目录 {ws} 位于仓库内部；建议放到仓库之外以免 git 操作误伤个人数据。")
    except ValueError:
        pass
    ws.mkdir(parents=True, exist_ok=True)
    cfg_path = ws / "profile.json"
    has_existing = cfg_path.is_file()
    existing: dict[str, Any] = {}
    if has_existing:
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"错误：已有 profile.json 无法解析：{cfg_path}（{exc}）") from exc
        if not isinstance(loaded, dict) or not loaded:
            raise SystemExit(f"错误：已有 profile.json 必须是非空 JSON 对象：{cfg_path}")
        for sec in ("paths", "presets", "exam_profile", "defaults", "weekly_review", "dashboard", "integrations"):
            val = loaded.get(sec)
            if val is not None and not isinstance(val, dict):
                raise SystemExit(f"错误：已有 profile.json 中 {sec} 字段必须是 JSON 对象，当前为 {type(val).__name__}")
        if loaded.get("enabled_subjects") is not None and not isinstance(loaded.get("enabled_subjects"), list):
            raise SystemExit(f"错误：已有 profile.json 中 enabled_subjects 字段必须是列表")
        existing = loaded

    if args.subjects is None:
        if has_existing:
            prev_subjects = [s for s in (existing.get("enabled_subjects") or []) if s in ALL_SUBJECTS]
            subjects = list(prev_subjects)
        else:
            subjects = list(ALL_SUBJECTS)
    else:
        req_subjects = [s.strip() for s in args.subjects.split(",") if s.strip()]
        if not req_subjects:
            ap.error("--subjects 不能为空；请至少指定一个科目（math,vocab,reading,writing,politics,major）")
        unknown = [s for s in req_subjects if s not in ALL_SUBJECTS]
        if unknown:
            ap.error(f"Unknown subject(s): {', '.join(unknown)}")
        if has_existing:
            prev_subjects = [s for s in (existing.get("enabled_subjects") or []) if s in ALL_SUBJECTS]
            subjects = list(dict.fromkeys(prev_subjects + [s for s in req_subjects if s not in prev_subjects]))
        else:
            subjects = list(dict.fromkeys(req_subjects))

    math_exam: str | None = None
    if args.math_exam is not None:
        raw_math = args.math_exam.strip()
        math_exam = MATH_EXAM_ALIASES.get(raw_math, raw_math)
        if math_exam not in VALID_MATH_EXAMS:
            ap.error("--math-exam 必须是 数学一 / 数学二 / 数学三（或别名 数一 / 数二 / 数三）")
        if "math" not in subjects:
            ap.error("--math-exam 仅在启用 math 科目时可用；如需启用请同时传入 --subjects math")

    english_exam: str | None = None
    if args.english_exam is not None:
        raw_en = args.english_exam.strip()
        english_exam = EN_EXAM_ALIASES.get(raw_en, raw_en)
        if english_exam not in {"en1", "en2"}:
            ap.error("--english-exam must be en1/en2/英语一/英语二")

    exam_date_clean: str | None = None
    if args.exam_date is not None:
        raw_ed = args.exam_date.strip()
        if not ISO_DATE_RE.fullmatch(raw_ed):
            ap.error("--exam-date must be YYYY-MM-DD")
        try:
            date.fromisoformat(raw_ed)
        except ValueError:
            ap.error("--exam-date must be a valid YYYY-MM-DD date")
        exam_date_clean = raw_ed

    if args.target_year is not None and not (2020 <= args.target_year <= 2099):
        ap.error("--target-year must be between 2020 and 2099")

    if args.timezone is not None:
        if _resolve_tz(args.timezone) is None:
            ap.error(f"--timezone 无法解析：{args.timezone!r}")

    existing_paths = dict(existing.get("paths") or {}) if has_existing else {}
    weekly_out, weekly_rel = _resolve_ws_target(ws, existing_paths, "weekly_output_dir", "./weekly-reviews")
    weekly_out.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {"weekly_output_dir": weekly_rel}

    if "math" in subjects:
        md, md_rel = _resolve_ws_target(ws, existing_paths, "math_dir", "./data/math")
        for sub in ("错题", "题干", "报告", "来源页"):
            (md / "正文" / sub).mkdir(parents=True, exist_ok=True)
        snap = md / "记录快照.json"
        if not snap.exists():
            _atomic_write_text(snap, json.dumps({"scope": "local-only", "tables": []}, ensure_ascii=False, indent=2) + "\n")
        paths["math_dir"] = md_rel

    if "vocab" in subjects:
        vd, vd_rel = _resolve_ws_target(ws, existing_paths, "vocab_dir", "./data/vocab")
        vd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-vocab/scripts/review.py", {"KAOYAN_VOCAB_DATA_DIR": str(vd), "KAOYAN_PROFILE_POINTER": str(ws / ".no-ptr")})
        paths["vocab_dir"] = vd_rel

    if "reading" in subjects:
        rd, rd_rel = _resolve_ws_target(ws, existing_paths, "reading_dir", "./data/reading")
        rd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-reading/scripts/stats.py", {"KAOYAN_READING_DATA_DIR": str(rd), "KAOYAN_PROFILE_POINTER": str(ws / ".no-ptr")})
        paths["reading_dir"] = rd_rel

    if "writing" in subjects:
        wd, wd_rel = _resolve_ws_target(ws, existing_paths, "writing_dir", "./data/writing")
        wd.mkdir(parents=True, exist_ok=True)
        rec = wd / "records.csv"
        if not rec.exists():
            _atomic_write_text(rec, "date,year,part,template,words,score,issues,focus,note,source,exam\n")
        paths["writing_dir"] = wd_rel

    if "politics" in subjects:
        pd, pd_rel = _resolve_ws_target(ws, existing_paths, "politics_dir", "./data/politics")
        pd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-politics/scripts/politics.py", {"KAOYAN_POLITICS_DATA_DIR": str(pd), "KAOYAN_PROFILE_POINTER": str(ws / ".no-ptr")})
        paths["politics_dir"] = pd_rel

    if "major" in subjects:
        store, store_rel = _resolve_ws_target(ws, existing_paths, "major_store", "./data/major/recite-store.json")
        store.parent.mkdir(parents=True, exist_ok=True)
        if not store.exists():
            _atomic_write_text(
                store,
                json.dumps(
                    {
                        "schema": 1,
                        "intervals": [1, 3, 7, 14, 30],
                        "binding": {},
                        "sources": {},
                        "questions": {},
                        "events": [],
                        "plans": {},
                        "batches": {},
                        "synced": {},
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
            )
        paths["major_store"] = store_rel

    default_math_q2 = {"高等数学": 5, "线性代数": 5}
    default_math_q13 = {"高等数学": 4, "线性代数": 3, "概率论与数理统计": 3}
    default_target_year = 2027
    default_timezone = "Asia/Shanghai"
    effective_target_year = args.target_year if args.target_year is not None else default_target_year
    effective_timezone = args.timezone.strip() if args.timezone is not None else default_timezone

    if "math" not in subjects:
        math_modules: dict[str, int] = {}
    elif math_exam in {"数学一", "数学三"}:
        math_modules = dict(default_math_q13)
    else:
        math_modules = dict(default_math_q2)

    base_profile: dict[str, Any] = {
        "schema": "kaoyan-skills-profile-v1",
        "exam_profile": {
            "math": math_exam if "math" in subjects else None,
            "english": english_exam,
            "major_name": args.major_name,
            "school": args.school,
            "target_year": effective_target_year,
        },
        "timezone": effective_timezone,
        "enabled_subjects": subjects,
        "paths": paths,
        "presets": _auto_presets(math_exam if "math" in subjects else None, english_exam, args.school, args.major_name, ws),
        "defaults": {
            "vocab_batch_size": 20,
            "major_daily_minutes": 30,
            "major_intervals": [1, 3, 7, 14, 30],
            "review_intervals": [1, 3, 7, 14, 30],
            "explanation_depth": "standard",
        },
        "weekly_review": {
            "enabled_modules": [s for s in subjects if s != "writing"],
            "cooldown_days": 14,
            "quotas": {
                "math_modules": math_modules,
                "vocab": 20,
                "reading_passages": 1,
                "politics": 10,
                "major": 1,
            },
        },
    }

    dashboard_defaults: dict[str, Any] = {
        "mode": "static",
        "output": "./views/dashboard.html",
        "refresh": "manual",
        "resources": [],
        "views": [],
    }
    integrations_defaults: dict[str, Any] = {
        "notion": {"enabled": False, "mode": "mirror", "subjects": [], "target_ref": ""},
        "obsidian": {"enabled": False, "mode": "export", "subjects": [], "target_ref": ""},
        "anki": {"enabled": False, "mode": "export", "subjects": [], "target_ref": ""},
    }

    if exam_date_clean is not None:
        base_profile["exam_profile"]["exam_date"] = exam_date_clean
    if args.with_dashboard:
        base_profile["dashboard"] = dashboard_defaults
        base_profile["integrations"] = integrations_defaults

    if has_existing:
        prev_subjects = list(existing.get("enabled_subjects") or [])
        newly_added = [s for s in subjects if s not in prev_subjects]
        old_math_modules = ((existing.get("weekly_review") or {}).get("quotas") or {}).get("math_modules")
        old_math_snapshot = dict(old_math_modules) if isinstance(old_math_modules, dict) else None
        merged = _deep_merge_defaults(existing, base_profile)
        merged["enabled_subjects"] = list(dict.fromkeys(prev_subjects + newly_added))

        wr = _ensure_dict_section(merged, "weekly_review")
        if not isinstance(wr.get("enabled_modules"), list):
            wr["enabled_modules"] = [s for s in prev_subjects if s != "writing"]
        for s in newly_added:
            if s != "writing" and s not in wr["enabled_modules"]:
                wr["enabled_modules"].append(s)
        manually_disabled = [s for s in subjects if s in prev_subjects and s != "writing" and s not in wr["enabled_modules"]]
        if manually_disabled:
            print(f"[NOTE] 保留 weekly_review.enabled_modules 中手动停用的科目：{','.join(manually_disabled)}")

        ep = _ensure_dict_section(merged, "exam_profile")
        if args.math_exam is not None:
            ep["math"] = math_exam
        if args.english_exam is not None:
            ep["english"] = english_exam
        if args.major_name:
            ep["major_name"] = args.major_name
        if args.school:
            ep["school"] = args.school
        if args.target_year is not None:
            ep["target_year"] = args.target_year
        if exam_date_clean is not None:
            ep["exam_date"] = exam_date_clean
        if args.timezone is not None:
            merged["timezone"] = args.timezone.strip()
        if args.with_dashboard:
            merged["dashboard"] = _deep_merge_defaults(merged.get("dashboard") or {}, dashboard_defaults)
            merged["integrations"] = _deep_merge_defaults(merged.get("integrations") or {}, integrations_defaults)

        new_auto = _auto_presets(ep.get("math"), ep.get("english"), str(ep.get("school") or ""), str(ep.get("major_name") or ""), ws)
        quotas = _ensure_dict_section(wr, "quotas")
        if args.math_exam is not None:
            _refresh_preset_field(
                merged, ws, "math_index", new_auto["math_index"],
                ["presets/math/math2-2009-2025/question-index-2009-2025.csv"],
                "切换数学卷种",
            )
            target_default = default_math_q13 if math_exam in {"数学一", "数学三"} else default_math_q2
            if old_math_snapshot in (None, {}, default_math_q2, default_math_q13):
                quotas["math_modules"] = dict(target_default)
            else:
                quotas["math_modules"] = dict(old_math_snapshot)
                print(f"[NOTE] 保留自定义 math_modules={old_math_snapshot}（合计 {sum(old_math_snapshot.values())} 题）")
        elif "math" in newly_added and not old_math_snapshot:
            quotas["math_modules"] = dict(math_modules)
        elif old_math_snapshot is not None:
            quotas["math_modules"] = dict(old_math_snapshot)
        if args.english_exam is not None:
            _refresh_preset_field(
                merged, ws, "english_notes", new_auto["english_notes"],
                ["presets/english/english1-2009-2025"],
                "切换英语卷种",
            )
            _refresh_preset_field(
                merged, ws, "writing_templates", new_auto["writing_templates"],
                ["presets/english/writing-en1/templates-and-bank.md"],
                "切换英语卷种",
            )
        if args.major_name or args.school:
            _refresh_preset_field(
                merged, ws, "major_index", new_auto["major_index"],
                ["presets/major/sjtu-827-mse-2015-2025/question-index-2015-2025.csv"],
                "切换专业课或院校",
            )
        cfg = merged
    else:
        cfg = base_profile

    _atomic_write_text(cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")

    ptr_msg = ""
    if args.set_default:
        ptr = _write_active_pointer(cfg_path)
        ptr_msg = f" pointer={ptr}"

    ep_final = cfg.get("exam_profile") or {}
    mm_final = ((cfg.get("weekly_review") or {}).get("quotas") or {}).get("math_modules") or {}
    math_total = sum(int(v) for v in mm_final.values()) if isinstance(mm_final, dict) else 0
    print(
        f"INITIALIZED: workspace={ws} subjects={cfg.get('enabled_subjects')} "
        f"math={ep_final.get('math')} english={ep_final.get('english')} "
        f"target_year={ep_final.get('target_year')} timezone={cfg.get('timezone')} "
        f"math_quota_total={math_total} profile={cfg_path}{ptr_msg}"
    )
    if args.with_dashboard:
        print(f"NEXT: python -B scripts/dashboard.py build --config \"{cfg_path}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
