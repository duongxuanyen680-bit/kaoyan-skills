"""Pure-local spaced-repetition ledger for Kaoyan major-course recitation. Stdlib only."""
from __future__ import annotations

import argparse
import contextlib
import copy
import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SKILL_ROOT = Path(__file__).resolve().parents[1]
RATINGS = {"熟练": 0, "模糊": 1, "有问题": 2, "忘记": 3}
KINDS = {"选择题", "简答/论述", "计算", "作图", "其他"}
STATES = {"未开始", "待复习", "待核对", "暂停"}
STRUCT_FIELDS = ("exam_code", "source", "year", "paper", "question_no", "subquestion")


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


def _resolve_store_path(*, allow_missing_path: bool = False):
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_MAJOR_DATA_DIR")
    if env_dir:
        return str(Path(env_dir).expanduser() / "recite-store.json")
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("major_store")
        if rel:
            target = Path(str(rel)).expanduser()
            return str(target if target.is_absolute() else (prof_path.parent / target).resolve())
        if explicit_prof and not allow_missing_path:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.major_store，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json、设置 KAOYAN_MAJOR_DATA_DIR 或传入 --store。"
            )
    return str(SKILL_ROOT / "data" / "recite-store.json")


def _profile_defaults():
    loaded = _load_active_profile()
    defaults = (loaded[0].get("defaults") or {}) if loaded else {}
    intervals = defaults.get("major_intervals")
    if not (isinstance(intervals, list) and intervals and all(type(x) is int and x > 0 for x in intervals) and intervals == sorted(set(intervals))):
        intervals = [1, 3, 7, 14, 30]
    minutes = defaults.get("major_daily_minutes")
    if not (type(minutes) in (int, float) and math.isfinite(minutes) and minutes > 0):
        minutes = 30
    return intervals, minutes


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def day(value):
    require(isinstance(value, str), "日期必须为 YYYY-MM-DD")
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value, "日期必须为 YYYY-MM-DD")
    return parsed


def positive(value):
    require(type(value) in (int, float) and math.isfinite(value) and value > 0,
            "时长必须为有限正数")
    return value


def question_anchor(q):
    struct_vals = tuple(str(q.get(f, "")).strip() for f in STRUCT_FIELDS)
    return (*struct_vals, str(q.get("source_page", "")).strip(), str(q.get("source_key", "")).strip())


def compute_item_id(q):
    struct_vals = [str(q.get(f, "")).strip() for f in STRUCT_FIELDS]
    if any(struct_vals):
        return "ITEM-" + digest(list(question_anchor(q)))[:16]
    return "ITEM-" + digest([q["source_page"], q["source_key"]])[:16]


def fresh():
    intervals, _ = _profile_defaults()
    return {"schema": 1, "intervals": intervals, "binding": {},
            "sources": {}, "questions": {}, "events": [], "plans": {},
            "batches": {}, "synced": {}}


def effective_events(store):
    replaced = {e["supersedes"] for e in store["events"] if e.get("supersedes")}
    return [e for e in store["events"] if e["id"] not in replaced]


def grouped(store):
    result = {}
    for event in effective_events(store):
        result.setdefault(event["qid"], []).append(event)
    return result


# >>> SHARED: advance_rule >>>
def _may_advance(*, correct: bool, independent: bool, first_today: bool, due: bool) -> bool:
    """Whether an answer may move the next review further out; a miss is scheduled by the caller at once."""
    return correct and independent and first_today and due
# <<< SHARED: advance_rule <<<


def summarize(store, qid, events):
    q = store["questions"][qid]
    by_day = {}
    for e in events:
        by_day.setdefault(e["date"], []).append(e)
    history = []
    for when, entries in sorted(by_day.items()):
        worst = max(entries, key=lambda e: RATINGS[e["rating"]])
        history.append({"date": when, "rating": worst["rating"],
                        "complete": any(e["complete"] for e in entries),
                        "issue": "；".join(dict.fromkeys(e["issue"] for e in entries if e["issue"]))})
    current = {}
    for e in events:
        if e["version"] == q["version"]:
            current.setdefault(e["date"], []).append(e)
    level, completed, due, recent = -1, 0, q["changed_on"], ""
    for when, entries in sorted(current.items()):
        rating = max((e["rating"] for e in entries), key=RATINGS.get)
        full = any(e["complete"] for e in entries)
        if not full and rating == "熟练":
            continue
        recent = rating
        completed += full
        if rating == "熟练":
            # Entries are already merged per day, so each day counts once.
            if not _may_advance(correct=True, independent=True, first_today=True, due=when >= due):
                continue
            level = min(level + 1, len(store["intervals"]) - 1)
        elif rating == "忘记":
            level = -1
        interval = store["intervals"][max(level, 0)] if rating == "熟练" else 1
        due = (day(when) + timedelta(days=interval)).isoformat()
    issues = [e["issue"] for e in sorted(events, key=lambda e: e["date"])
              if e["version"] == q["version"] and e["issue"]]
    state = q.get("state", "未开始")
    if state not in {"暂停", "待核对"}:
        state = "待复习" if current else "未开始"
    return {"state": state, "rating": recent, "next_review": due,
            "last_review": next((h["date"] for h in reversed(history) if h["complete"]), None),
            "review_count": sum(h["complete"] for h in history),
            "problem_count": sum(h["rating"] != "熟练" for h in history),
            "level": level, "issue": issues[-1] if issues else "",
            "history": history[-5:], "version_reviews": completed}


def snapshot(store, qid, events):
    if qid == "TODAY":
        plans = list(store["plans"].values())
        plan = max(reversed(plans), key=lambda p: p["date"])
        return {"properties": {}, "sections": {"今日复习": {k: plan[k] for k in
                ("plan_id", "date", "minutes", "tasks", "deferred")}}}
    q = store["questions"][qid]
    s = summarize(store, qid, events)
    props = {"题目": q["title"], "章节": q["chapter"], "题型": q["kind"],
             "原题链接": q["url"], "复习状态": s["state"], "最近自评": s["rating"] or None,
             "下次复习": s["next_review"] if s["state"] not in {"暂停", "待核对"} else None,
             "最近复习": s["last_review"], "复习次数": s["review_count"],
             "问题次数": s["problem_count"], "当前薄弱点": s["issue"],
             "关联知识点": q.get("tags", []), "题目ID": qid}
    sections = {"背诵任务": q.get("task", "闭卷回忆原题答案，并对照原答案检查遗漏。"),
                "回忆提示": q.get("hint", ""), "记忆辅助": q.get("aid", ""),
                "当前卡点": {"已报告": s["issue"], "待确认": q.get("suspected", "")},
                "最近复习": s["history"]}
    return {"properties": props, "sections": sections}


def execute(store, request):
    """Apply to an in-memory copy; caller commits only on complete success."""
    require(isinstance(request, dict), "请求需要 JSON 对象")
    op = request["op"]
    if op == "bind":
        allowed = {"source_pages", "database_id", "data_source_id", "today_page_id"}
        require(set(request["binding"]) <= allowed, "未知绑定字段")
        store["binding"].update(request["binding"])
        if "intervals" in request:
            values = request["intervals"]
            require(isinstance(values, list) and values and all(type(x) is int and x > 0 for x in values)
                    and values == sorted(set(values)), "间隔必须递增且为正整数")
            store["intervals"] = values
        return {"binding": store["binding"], "intervals": store["intervals"]}
    if op == "upsert":
        when = day(request["date"]).isoformat()
        changed = []
        allowed_fields = {
            "id", "source_page", "source_key", "title", "chapter", "kind",
            "url", "question", "answer", "wrong_choices", "tags", "minutes",
            "task", "hint", "aid", "suspected", "state", "format_only", "revise",
            *STRUCT_FIELDS,
        }
        anchors = {question_anchor(q): key for key, q in store["questions"].items()}
        for incoming in request.get("questions", []):
            require(set(incoming) <= allowed_fields, "未知题目字段")
            normalized_in = dict(incoming)
            for sf in STRUCT_FIELDS:
                if sf in normalized_in and normalized_in[sf] is not None:
                    normalized_in[sf] = str(normalized_in[sf]).strip()
            explicit_id = normalized_in.get("id")
            revise = normalized_in.get("revise", False)
            require(type(revise) is bool, "revise 需要布尔值")
            key = explicit_id
            if not key:
                require(normalized_in.get("source_page") and normalized_in.get("source_key"), "新题需要稳定题源定位")
                key = compute_item_id(normalized_in)
            old = store["questions"].get(key)
            require(old is not None or (normalized_in.get("source_page") and normalized_in.get("source_key")),
                    "新题不能仅凭 ID 创建")
            q = copy.deepcopy(old or {})
            q.update({k: v for k, v in normalized_in.items() if k not in {"id", "format_only", "revise"}})
            for field in ("source_page", "source_key", "title", "chapter", "kind", "question"):
                require(isinstance(q.get(field), str) and q[field].strip(), "缺少文本字段：" + field)
            for sf in STRUCT_FIELDS:
                if sf in q:
                    require(isinstance(q[sf], str), "结构化定位字段需要文本：" + sf)
            q.setdefault("url", "")
            require(isinstance(q["url"], str), "来源链接/路径需要文本")
            require(q["kind"] in KINDS and q.get("state", "未开始") in STATES, "题型或状态不合法")
            require(isinstance(q.get("answer", ""), str), "答案需要文本")
            for field in ("task", "hint", "aid", "suspected"):
                require(field not in q or isinstance(q[field], str), "辅助字段需要文本")
            require(isinstance(q.get("tags", []), list) and all(isinstance(t, str) for t in q.get("tags", [])),
                    "知识点需要字符串列表")
            require("wrong_choices" not in q or isinstance(q["wrong_choices"], list), "错选需要列表")
            require(not old or question_anchor(q) == question_anchor(old),
                    "题源定位不可静默变更")
            anchor = question_anchor(q)
            require(anchors.get(anchor, key) == key, "重复题源")
            anchors[anchor] = key
            q["minutes"] = positive(q.get("minutes", 2 if q["kind"] == "选择题" else 5))
            q.setdefault("answer", "")
            if not q["answer"].strip():
                q["state"] = "待核对"
            content_changed = old and (q["question"], q["answer"]) != (old["question"], old["answer"])
            formatting = normalized_in.get("format_only", False)
            require(type(formatting) is bool, "format_only 需要布尔值")
            if formatting and content_changed:
                require(all("".join(q[f].split()) == "".join(old[f].split()) for f in ("question", "answer")),
                        "仅空白变化可标 format_only；其他更改重新核对")
            if content_changed and not formatting and not explicit_id and not revise:
                raise ValueError("同锚点题干或答案不同；若为跨年/跨卷新题请补充 year/paper/question_no/exam_code/source 定位，若为修订原题请传入 id 或设 revise=true")
            if not old or (content_changed and not formatting):
                q["version"] = old["version"] + 1 if old else 1
                q["changed_on"] = when
                if old:
                    q.setdefault("versions", []).append({k: copy.deepcopy(old[k]) for k in
                                                        ("version", "changed_on", "question", "answer")})
                    for field in ("hint", "aid", "suspected", "task"):
                        q[field] = normalized_in.get(field, "")
                    q["state"] = normalized_in.get("state", "暂停" if old.get("state") == "暂停" else "未开始") if q["answer"].strip() else "待核对"
            store["questions"][key] = q
            if q != old:
                changed.append(key)
        for source in request.get("sources", []):
            require(isinstance(source.get("id"), str) and isinstance(source.get("content"), str), "题源缓存格式错误")
            store["sources"][source["id"]] = {k: source.get(k) for k in ("content", "edited_at", "fetched_at")}
        return {"changed": changed, "count": len(store["questions"])}
    events_by_q = grouped(store)
    if op == "inspect":
        ids = request.get("ids", [])
        if not ids:
            return {"count": len(store["questions"]), "binding": store["binding"],
                    "source_versions": {k: {"edited_at": v["edited_at"], "fetched_at": v["fetched_at"]}
                                        for k, v in store["sources"].items()}}
        result = []
        for key in ids:
            q = store["questions"][key]
            row = {"id": key, "title": q["title"], "url": q["url"],
                   "summary": summarize(store, key, events_by_q.get(key, [])),
                   "version": q["version"], "suspected": q.get("suspected", "")}
            for sf in STRUCT_FIELDS:
                if q.get(sf):
                    row[sf] = q[sf]
            if request.get("include_source"):
                row.update({k: q.get(k) for k in ("question", "answer", "wrong_choices", "task", "hint", "aid")})
            result.append(row)
        return result
    if op == "plan":
        when = day(request["date"]).isoformat()
        _, default_minutes = _profile_defaults()
        minutes = positive(request.get("minutes", default_minutes))
        pid = request["plan_id"]
        require(isinstance(pid, str) and pid, "需要计划 ID")
        rehearsals = request.get("rehearsal_ids", [])
        require(isinstance(rehearsals, list) and all(k in store["questions"] for k in rehearsals), "重背题目不明")
        signature = digest({"date": when, "minutes": minutes, "rehearsal_ids": rehearsals})
        if pid in store["plans"]:
            require(store["plans"][pid]["signature"] == signature, "计划 ID 已用于不同请求")
            return store["plans"][pid]
        candidates = []
        for key, q in store["questions"].items():
            s = summarize(store, key, events_by_q.get(key, []))
            if s["state"] in {"待核对", "暂停"} or (s["next_review"] > when and key not in rehearsals):
                continue
            priority = -1 if key in rehearsals else (2 if s["state"] == "未开始" else (0 if s["problem_count"] else 1))
            candidates.append(((priority, -s["problem_count"], s["next_review"], key), key))
        remaining, tasks = minutes, []
        for _, key in sorted(candidates):
            if remaining <= 0:
                break
            q = store["questions"][key]
            duration = min(q["minutes"], remaining)
            tasks.append({"id": key, "title": q["title"], "url": q["url"], "minutes": duration,
                          "whole": duration >= q["minutes"], "version": q["version"],
                          "task": q.get("task") or "闭卷回忆并对照原答案检查；分段任务只完成本次容量内部分。"})
            remaining -= duration
        plan = {"plan_id": pid, "date": when, "minutes": minutes - remaining, "tasks": tasks,
                "deferred": len(candidates) - len(tasks), "signature": signature}
        store["plans"][pid] = plan
        return plan
    if op == "feedback":
        batch = request["batch_id"]
        require(isinstance(batch, str) and batch, "需要稳定批次 ID")
        fingerprint = digest(request)
        if batch in store["batches"]:
            require(store["batches"][batch] == fingerprint, "批次 ID 已用于其他反馈")
            return {"duplicate": True, "batch_id": batch}
        when = day(request["date"]).isoformat()
        entries = list(request.get("entries", []))
        ids = [e["id"] for e in entries]
        require(len(ids) == len(set(ids)), "一批中同题只提交一次")
        require(type(request.get("rest_completed", False)) is bool, "rest_completed 需要布尔值")
        if request.get("rest_completed"):
            plan = store["plans"][request["plan_id"]]
            require(plan["date"] == when, "其余完成只能用于指定同日计划")
            plan_task_ver = {task["id"]: task["version"] for task in plan["tasks"]}
            already_reported = {
                e["qid"]
                for e in effective_events(store)
                if e.get("plan_id") == plan["plan_id"]
                and e.get("date") == when
                and e.get("version") == plan_task_ver.get(e["qid"])
            }
            for task in plan["tasks"]:
                require(task["version"] == store["questions"][task["id"]]["version"], "计划中的答案版本已变，请重新安排")
                if task["id"] not in ids and task["id"] not in already_reported and task["whole"]:
                    entries.append({"id": task["id"], "rating": "熟练", "complete": True,
                                    "raw": request.get("raw", "其余任务已完成且无问题")})
        require(entries, "没有可登记反馈")
        active = {e["id"]: e for e in effective_events(store)}
        plan_id = request.get("plan_id")
        plan_obj = None
        plan_versions = {}
        plan_task_ids = set()
        if plan_id:
            require(plan_id in store["plans"], f"找不到计划：{plan_id}")
            plan_obj = store["plans"][plan_id]
            plan_versions = {t["id"]: t["version"] for t in plan_obj["tasks"]}
            plan_task_ids = set(plan_versions)
        recorded = []
        for i, item in enumerate(entries):
            q = store["questions"][item["id"]]
            if "expected_version" in item and item["expected_version"] is not None:
                exp_ver = item["expected_version"]
                require(type(exp_ver) is int and exp_ver > 0, "expected_version 必须是正整数")
                require(
                    exp_ver == q["version"],
                    f"题目 {item['id']} 答案版本已变化（基线 v{exp_ver}，当前 v{q['version']}），请先对照新版答案再登记",
                )
            require(plan_versions.get(item["id"], q["version"]) == q["version"], "计划答案版本已变化")
            is_extra = False
            if plan_id and item["id"] not in plan_task_ids:
                require(
                    item.get("extra") is True,
                    f"题目 {item['id']} 不在计划 {plan_id} 中；若为主动加练请省略 plan_id 或显式标注 extra=true",
                )
                is_extra = True
            require(q.get("state") not in {"待核对", "暂停"}, "暂停或待核对题不能登记为正常复习")
            require(when >= q["changed_on"], "不能把旧日期反馈用于新答案版本")
            rating = item["rating"]
            require(rating in RATINGS, "未知自评结果")
            require(type(item.get("complete")) is bool, "必须明确整题是否完成")
            require(isinstance(item.get("issue", ""), str) and isinstance(item.get("raw", ""), str), "反馈需要文本")
            replaced = item.get("supersedes")
            replaced_target = None
            if replaced:
                replaced_target = active.get(replaced)
                require(replaced_target and (replaced_target["qid"], replaced_target["date"], replaced_target["version"]) ==
                        (item["id"], when, q["version"]), "修正必须指向同题同日同版本有效事件")
            raw_source = (
                item.get("source")
                if isinstance(item.get("source"), str) and item.get("source").strip()
                else (
                    request.get("source")
                    if isinstance(request.get("source"), str) and request.get("source").strip()
                    else ""
                )
            )
            if raw_source == "weekly_review":
                require(
                    "expected_version" in item and item["expected_version"] is not None,
                    f"周练回写题目 {item['id']} 必须提供有效的正整数 expected_version；若旧清单缺少答案版本，请先对照当前题库重新核对",
                )
            effective_plan_id = None
            if replaced_target is not None:
                orig_pid = replaced_target.get("plan_id")
                if plan_id and not is_extra:
                    if orig_pid and orig_pid != plan_id:
                        require(False, "更正事件的 plan_id 与被替代事件不一致")
                    effective_plan_id = plan_id
                elif orig_pid:
                    effective_plan_id = orig_pid
            elif plan_id and not is_extra:
                effective_plan_id = plan_id
            if is_extra:
                source_tag = "extra"
            elif effective_plan_id:
                source_tag = raw_source or (replaced_target.get("source") if replaced_target else None) or "plan"
            else:
                source_tag = raw_source or "adhoc"
            event = {"id": batch + ":" + str(i), "qid": item["id"], "version": q["version"],
                     "date": when, "rating": rating, "complete": item["complete"],
                     "issue": item.get("issue", ""), "raw": item.get("raw", request.get("raw", "")),
                     "supersedes": replaced, "source": source_tag}
            if effective_plan_id:
                event["plan_id"] = effective_plan_id
            store["events"].append(event)
            if "minutes" in item:
                positive(item["minutes"])
                if item["complete"]:
                    q["minutes"] = item["minutes"]
            recorded.append({"id": item["id"], "event_id": event["id"], "source": source_tag})
        store["batches"][batch] = fingerprint
        return {"recorded": recorded}
    if op == "export-md":
        scope = request.get("scope", "index")
        if scope == "today":
            if not store["plans"]:
                return {"markdown": "# 今日专业课背诵计划\n\n暂无已保存的计划。\n"}
            plans = list(store["plans"].values())
            plan = store["plans"][request["plan_id"]] if request.get("plan_id") else max(reversed(plans), key=lambda p: p["date"])
            lines = [f"# 今日专业课背诵计划（{plan['date']}）", "", f"预计用时：{plan['minutes']} 分钟｜顺延：{plan['deferred']} 题", ""]
            for i, t in enumerate(plan["tasks"], 1):
                mark = "整题" if t["whole"] else "分段"
                lines.append(f"{i}. **{t['title']}**（{t['minutes']} 分钟，{mark}） — {t['task']}")
            return {"markdown": "\n".join(lines) + "\n", "plan_id": plan["plan_id"]}
        lines = ["# 专业课背诵总览", "", "| 题目 | 年份 | 章节 | 题型 | 状态 | 最近自评 | 下次复习 | 问题日数 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for key in sorted(store["questions"]):
            q = store["questions"][key]
            s = summarize(store, key, events_by_q.get(key, []))
            lines.append(f"| {q['title']} | {q.get('year') or '-'} | {q['chapter']} | {q['kind']} | {s['state']} | {s['rating'] or '-'} | {s['next_review']} | {s['problem_count']} |")
        return {"markdown": "\n".join(lines) + "\n", "count": len(store["questions"])}
    if op == "diff":
        rows = []
        keys = request.get("ids", list(store["questions"]) + (["TODAY"] if store["plans"] else []))
        for key in keys:
            desired = snapshot(store, key, events_by_q.get(key, []))
            previous = store["synced"].get(key, {})
            old = previous.get("snapshot", {})
            changes = {group: {k: v for k, v in desired[group].items() if k not in old.get(group, {}) or old[group][k] != v}
                       for group in ("properties", "sections")}
            if any(changes.values()):
                rows.append({"id": key, "page_id": previous.get("page_id"),
                             "digest": digest(desired), **changes})
        return {"binding": store["binding"], "changes": rows}
    if op == "ack":
        confirmed = []
        for receipt in request["receipts"]:
            key = receipt["id"]
            require(receipt.get("verified") is True and isinstance(receipt.get("page_id"), str)
                    and receipt["page_id"], "只接受读回验证后的页面回执")
            if key == "TODAY":
                require(receipt["page_id"] == store["binding"].get("today_page_id"), "今日清单页面未正确绑定")
            desired = snapshot(store, key, events_by_q.get(key, []))
            require(receipt["digest"] == digest(desired), "本地已变化；过时回执不能清除待同步状态")
            previous = store["synced"].get(key)
            require(not previous or previous["page_id"] == receipt["page_id"], "不能静默更换已绑定镜像页")
            store["synced"][key] = {"page_id": receipt["page_id"], "snapshot": desired}
            confirmed.append(key)
        return {"confirmed": confirmed}
    raise ValueError("未知操作：" + str(op))


def run(path, request):
    path = Path(path)
    require(isinstance(request, dict), "请求需要 JSON 对象")
    mutating = request.get("op") not in {"inspect", "diff", "export-md"}
    if not mutating and not path.exists():
        return execute(fresh(), request)
    if mutating:
        path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    ctx = _file_lock(lock, timeout=15.0) if mutating else contextlib.nullcontext()
    with ctx:
        store = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else fresh()
        require(isinstance(store, dict), "存储文件根节点必须是 JSON 对象")
        require(store.get("schema") == 1, "不支持的数据版本")
        before = copy.deepcopy(store)
        result = execute(store, request)
        if mutating and store != before:
            payload = json.dumps(store, ensure_ascii=False, separators=(",", ":"))
            if path.exists():
                shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
            _atomic_write_text(path, payload, encoding="utf-8")
        return result


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", default=None)
    parser.add_argument("--input", required=True, help="UTF-8 request JSON file, or - for stdin")
    args = parser.parse_args()
    try:
        store_path = args.store if args.store else _resolve_store_path()
        request = json.load(sys.stdin) if args.input == "-" else json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
        print(json.dumps(run(store_path, request), ensure_ascii=False, separators=(",", ":")))
    except (ValueError, KeyError, TypeError, OSError, UnicodeDecodeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
