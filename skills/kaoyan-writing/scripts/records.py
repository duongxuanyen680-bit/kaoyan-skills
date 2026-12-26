"""Local practice log for kaoyan-writing. Pure-local CSV, BOM-free UTF-8.

python -X utf8 records.py add --year 2024 --part B --template 5 --words 176 --score 13 \
    --issues "数据事实;句式重复" --focus "先算倍数再选句" [--exam en1|en2] [--date 2026-09-30] [--note "..."]
python -X utf8 records.py stats [--part A|B] [--exam en1|en2] [--last N]
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import ctypes
import datetime
import io
import json
import math
import os
import re
import sys
import tempfile
import time
from collections import Counter
from datetime import timedelta, timezone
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


def _resolve_data_dir() -> Path:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_WRITING_DATA_DIR") or os.environ.get("WRITING_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("writing_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
        if explicit_prof:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.writing_dir，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json 或设置 KAOYAN_WRITING_DATA_DIR。"
            )
    return SKILL_ROOT / "data"


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(timezone.utc)


def _today_local() -> datetime.date:
    loaded = _load_active_profile()
    if loaded:
        tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai")
        tz = _resolve_tz(tz_name)
        if tz is not None:
            return _utc_now().astimezone(tz).date()
    return _utc_now().astimezone().date()


DATA_DIR: Path | None = None
DATA: Path | None = None


def _ensure_paths() -> None:
    global DATA_DIR, DATA
    if DATA_DIR is None:
        DATA_DIR = _resolve_data_dir()
    if DATA is None:
        DATA = DATA_DIR / "records.csv"


LEGACY_FIELDS = ["date", "year", "part", "template", "words", "score", "issues", "focus", "note", "source"]
FIELDS = [*LEGACY_FIELDS, "exam"]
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
CUSTOM_YEARS = {"自拟", "模拟"}
ISSUES = {
    "任务缺项", "结构错位", "数据事实", "格式署名", "倒装虚拟", "槽位词性", "分词主语",
    "主谓时态", "冠词单复数", "拼写", "标签残留", "泛化填空", "论证断裂", "句式重复",
    "字数分段", "表达单调",
}


def _normalize_exam(raw: str | None) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    mapped = EN_EXAM_ALIASES.get(text) or EN_EXAM_ALIASES.get(text.lower())
    if not mapped:
        raise ValueError(f"无效卷种：{raw!r}（可选 en1 / en2 / 英语一 / 英语二 / 201 / 204）")
    return mapped


def _validate_year(raw: str) -> str:
    text = str(raw or "").strip()
    if text in CUSTOM_YEARS:
        return text
    if re.fullmatch(r"\d{4}", text) and 1990 <= int(text) <= 2099:
        return text
    raise ValueError(f"无效年份：{raw!r}（须为 1990–2099 四位年份，或 自拟 / 模拟）")


def _validate_date(raw: str) -> str:
    text = str(raw or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError(f"日期必须为 YYYY-MM-DD：{raw!r}")
    try:
        parsed = datetime.date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"无效日期：{raw!r}") from exc
    if parsed.isoformat() != text:
        raise ValueError(f"日期必须为 YYYY-MM-DD：{raw!r}")
    return text


def _max_score_for(part: str | None, exam: str) -> float:
    if part == "A":
        return 10.0
    if part == "B":
        return 15.0 if exam == "en2" else 20.0
    return 30.0


def _parse_score(raw: str, *, part: str | None = None, exam: str = "") -> tuple[float, str]:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("分数不能为空")
    max_score = _max_score_for(part, exam)
    if "/" in text:
        parts = text.split("/")
        if len(parts) != 2:
            raise ValueError(f"无法解析分数格式：{text!r}（请使用数字或 X/Y，例如 12 或 12/15）")
        try:
            num = float(parts[0].strip())
            den = float(parts[1].strip())
        except ValueError as exc:
            raise ValueError(f"无法解析分数格式：{text!r}") from exc
        if not (math.isfinite(num) and math.isfinite(den)) or den <= 0 or den > max_score:
            raise ValueError(f"分母须在 (0, {max_score:g}] 范围内：{text!r}")
        if num < 0 or num > den:
            raise ValueError(f"分数须满足 0 <= 得分 <= 满分：{text!r}")
        return num, f"{num:g}"
    try:
        val = float(text)
    except ValueError as exc:
        raise ValueError(f"无法解析分数：{text!r}（请使用数字或 X/Y，例如 12 或 12/15）") from exc
    if not math.isfinite(val) or val < 0 or val > max_score:
        raise ValueError(f"分数须在 0 到 {max_score:g} 之间：{text!r}")
    return val, f"{val:g}"


def _load_with_line_no():
    _ensure_paths()
    if not DATA.exists():
        return []
    with DATA.open(encoding="utf-8-sig", newline="") as f:
        rows = []
        for ln, r in enumerate(csv.DictReader(f), start=2):
            norm = {k: (r.get(k) or "") for k in FIELDS}
            rows.append((ln, norm))
        return rows


def load():
    return [row for _, row in _load_with_line_no()]


def _format_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: (r.get(k) or "") for k in FIELDS})
    return buf.getvalue()


def add(a):
    _ensure_paths()
    part = str(a.part or "").strip()
    if part not in {"A", "B"}:
        raise SystemExit(f"无效 part：{a.part!r}（仅支持 A 或 B）")
    try:
        year = _validate_year(a.year)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    if a.date is not None:
        try:
            record_date = _validate_date(a.date)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    else:
        record_date = _today_local().isoformat()
    try:
        exam = _normalize_exam(getattr(a, "exam", None))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    issues = [i.strip() for i in str(a.issues or "").split(";") if i.strip()]
    bad = [i for i in issues if i not in ISSUES]
    if bad:
        raise SystemExit(f"未知问题类型: {bad}；可选: {sorted(ISSUES)}")
    try:
        words = int(str(a.words).strip())
    except ValueError as exc:
        raise SystemExit(f"词数必须是正整数：{a.words!r}") from exc
    if words <= 0:
        raise SystemExit(f"词数必须是正整数：{a.words!r}")
    raw_score = str(a.score).strip()
    try:
        _, norm_score = _parse_score(raw_score, part=part, exam=exam)
    except ValueError as exc:
        raise SystemExit(f"无效估分：{exc}") from exc

    with _file_lock(DATA_DIR / ".store.lock", timeout=15.0):
        rows = load()
        past = Counter(i for r in rows for i in r["issues"].split(";") if i)
        rows.append({
            "date": record_date,
            "year": year,
            "part": part,
            "template": str(a.template),
            "words": str(words),
            "score": norm_score,
            "issues": ";".join(issues),
            "focus": str(a.focus),
            "note": a.note or "",
            "source": a.source or "",
            "exam": exam,
        })
        _atomic_write_text(DATA, _format_csv(rows), encoding="utf-8")
    print("已记录。")
    if "/" in raw_score:
        print(f"  已将估分 {raw_score} 规范化为 {norm_score}")
    for i in issues:
        if past[i]:
            print(f"  重复问题: {i}（此前 {past[i]} 次，本次第 {past[i] + 1} 次）")


def stats(a):
    _ensure_paths()
    if a.last is not None and a.last < 1:
        raise SystemExit("--last 必须为正整数（>= 1）")
    try:
        exam_filter = _normalize_exam(getattr(a, "exam", None))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    indexed = []
    for ln, r in _load_with_line_no():
        if a.part and r["part"] != a.part:
            continue
        if exam_filter:
            raw_row_exam = (r.get("exam") or "").strip()
            row_exam = EN_EXAM_ALIASES.get(raw_row_exam) or EN_EXAM_ALIASES.get(raw_row_exam.lower(), raw_row_exam)
            if row_exam != exam_filter:
                continue
        indexed.append((ln, r))
    if a.last is not None:
        indexed = indexed[-a.last:]
    if not indexed:
        print("暂无记录。")
        return
    rows = [r for _, r in indexed]
    print(f"篇数: {len(rows)}")
    for part in "AB":
        s = []
        for ln, r in indexed:
            if r["part"] != part or not (r.get("score") or "").strip():
                continue
            raw_row_exam = (r.get("exam") or "").strip()
            row_exam = EN_EXAM_ALIASES.get(raw_row_exam) or EN_EXAM_ALIASES.get(raw_row_exam.lower(), "")
            try:
                val, _ = _parse_score(r["score"], part=part, exam=row_exam)
                s.append(val)
            except ValueError:
                print(f"警告：records.csv 第 {ln} 行 score={r['score']!r} 无效，已跳过该行估分统计", file=sys.stderr)
        if s:
            print(f"Part {part} 估分: 平均 {sum(s) / len(s):.1f}，最近 {' → '.join(f'{x:g}' for x in s[-5:])}")
    c = Counter(i for r in rows for i in r["issues"].split(";") if i)
    print("问题频次:", "，".join(f"{k} {v}" for k, v in c.most_common()))
    print("最近重点:", rows[-1]["focus"])


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("--year", required=True)
    p.add_argument("--part", choices=["A", "B"], required=True)
    for k in ["template", "words", "score", "issues", "focus"]:
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--exam", help="卷种：en1 / en2（也支持 英语一/英语二/201/204）")
    p.add_argument("--date")
    p.add_argument("--note")
    p.add_argument("--source", help="习作来源路径或标识（可选）")
    s = sub.add_parser("stats")
    s.add_argument("--part", choices=["A", "B"])
    s.add_argument("--exam", help="按卷种筛选：en1 / en2")
    s.add_argument("--last", type=int)
    a = ap.parse_args()
    try:
        _ensure_paths()
        add(a) if a.cmd == "add" else stats(a)
    except (OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"错误：{exc}") from exc


if __name__ == "__main__":
    main()
