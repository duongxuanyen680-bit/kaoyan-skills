#!/usr/bin/env python3
"""Authoritative shared helpers synced into standalone skill scripts.

Individual skill directories remain zero-import and copyable outside the repo.
Run `python -B scripts/sync_shared.py --write` after editing any block below.
"""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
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


# === SHARED_BLOCK: exam_aliases ===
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
# === END_SHARED_BLOCK: exam_aliases ===


# === SHARED_BLOCK: math_body_naming ===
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
# === END_SHARED_BLOCK: math_body_naming ===


# === SHARED_BLOCK: weekly_spoiler_validation ===
ANSWER_DIVIDER = "## 参考答案与历史诊断（作答后再核对）"
SPOILER_NAMED_FIELD_RE = re.compile(
    r"(?:参考答案|标准答案|正确答案|核心诊断|一句话教训|错因机制指纹|我的答案|错误类型|深层错因|参考解析|标准解析)\s*[：:]"
)
SPOILER_LINE_FIELD_RE = re.compile(
    r"^\s*(?:[-*>]\s*)?(?:\*\*\s*)?(?:答案|解析|解答|解|思路|题眼|诊断|错因|教训)\s*(?:\*\*\s*)?[：:]",
    re.M,
)
SPOILER_HEADING_RE = re.compile(
    r"^\s*#{1,6}\s+(?:[\*【\[]\s*)?(?:参考答案|标准答案|正确答案|答案|参考解析|标准解析|解析|解答|题解|完整推导|深讲|作答记录|复盘记录|题眼|解题思路|核心诊断|错因分析|错因|教训|卡点|错因机制指纹)(?:\s*[\*】\]])?(?:\s*(?:$|[｜|:：\-—（(【\[与及]))",
    re.M,
)
SPOILER_COMPOUND_HEADING_RE = re.compile(
    r"^\s*#{1,6}\s*(?:[\*【\[]\s*)?(?:参考答案|标准答案|答案解析|解答过程|解题过程|解析过程|完整解析|完整推导|思路分析|证明过程|详解)(?:\s*[\*】\]])?(?=$|[\s｜|:：\-—（(【\[与及])",
    re.M,
)
SPOILER_BOLD_RE = re.compile(
    r"^\s*\*\*\s*(?:完整推导|深讲|作答记录|复盘记录|题眼|解题思路|参考解析|标准解析|参考答案|标准答案|核心诊断|解析|解答|答案)\s*(?:[：:].*)?\*\*\s*$",
    re.M,
)
SPOILER_BRACKET_RE = re.compile(
    r"【\s*(?:(?:参考|标准|正确)?答案|(?:试题|参考|标准|答案)?解析|解答|思路|分析|点评|证明|题解|详解)\s*】"
)
SPOILER_INLINE_ANSWER_RE = re.compile(
    r"(?:^|[\s（(。；;！!？?]\s*|\d+[.、)）]\s*)(?:本题)?(?:参考|标准|正确)?答案\s*(?:为|是|[:：])\s*[A-Za-z0-9（(√×对错]|[(（]\s*(?:参考|标准|正确)?答案\s*[:：]",
    re.M,
)
SPOILER_CHOICE_PROSE_RE = re.compile(
    r"(?:因此|所以|综上|故)?\s*(?:本题)?(?:故选|应选|正确答案为|答案选)\s*[A-Da-d]{1,4}(?![A-Za-z0-9_])"
)
SPOILER_PROOF_RE = re.compile(
    r"^\s*(?:[-*>]\s*)?(?:\*\*\s*)?证明\s*(?:\*\*\s*)?[:：]",
    re.M,
)
SPOILER_REGEXES = (
    SPOILER_NAMED_FIELD_RE,
    SPOILER_LINE_FIELD_RE,
    SPOILER_HEADING_RE,
    SPOILER_COMPOUND_HEADING_RE,
    SPOILER_BOLD_RE,
    SPOILER_BRACKET_RE,
    SPOILER_INLINE_ANSWER_RE,
    SPOILER_CHOICE_PROSE_RE,
    SPOILER_PROOF_RE,
)
STRICT_STEM_HEADING_RE = re.compile(r"^#{2,3}\s*原题\s*$")
ITEM_ANCHOR_RE = re.compile(r"^<!-- kaoyan-item: (.+?) -->$", re.M)
ITEM_HEADING_RE = re.compile(r"^### (\d+)\. (.+)$", re.M)
SECTION_HEADING_RE = re.compile(r"^## \d+\. .+（\d+ 项）$")
FORMAL_MANIFEST_RE = re.compile(r"^manifest-\d{4}-\d{2}-\d{2}(?:-[\w-]+)?\.json$")
_WEEKLY_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def find_spoilers(text: str) -> list[str]:
    hits: list[str] = []
    for rx in SPOILER_REGEXES:
        for m in rx.finditer(text):
            val = m.group(0).strip()
            if val:
                hits.append(val)
    return hits


def has_spoiler(text: str) -> bool:
    return any(rx.search(text) for rx in SPOILER_REGEXES)


def _norm_block(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def _normalize_uid(uid: str) -> str:
    if uid.startswith("math:"):
        rest = uid[len("math:"):]
        ex, sep, ident = rest.partition("|")
        if sep and ex in MATH_EXAM_ALIASES:
            return f"math:{MATH_EXAM_ALIASES[ex]}|{ident}"
    return uid


def _validate_manifest_structure(manifest: dict) -> list[str]:
    errs: list[str] = []
    sections = manifest.get("sections")
    if not isinstance(sections, dict):
        return ["manifest sections 必须是对象"]
    section_uids: list[str] = []
    for bkey, arr in sections.items():
        if not isinstance(arr, list):
            errs.append(f"清单分节 {bkey} 必须是列表")
            continue
        for idx, it in enumerate(arr, 1):
            if not isinstance(it, dict):
                errs.append(f"清单条目无效：{bkey} #{idx}")
                continue
            uid = "" if it.get("uid") is None else str(it.get("uid")).strip()
            if not uid:
                errs.append(f"清单条目缺少 uid：{bkey} #{idx}")
            else:
                section_uids.append(uid)
            if not _norm_block(str(it.get("prompt") or "")):
                errs.append(f"manifest {bkey} #{idx}（{uid or '?'}）题干为空")
    if len(section_uids) != len(set(section_uids)):
        errs.append("manifest sections 中存在重复 uid")
    if len(section_uids) != manifest.get("total_selected"):
        errs.append("manifest selected 总数与各模块之和不一致")
    raw_selected = manifest.get("selected_ids")
    if not isinstance(raw_selected, list):
        errs.append("manifest selected_ids 必须是列表")
    else:
        selected_ids = [str(x) for x in raw_selected]
        if len(selected_ids) != len(set(selected_ids)):
            errs.append("manifest selected_ids 存在重复")
        missing = sorted(set(section_uids) - set(selected_ids))
        extra = sorted(set(selected_ids) - set(section_uids))
        if missing:
            errs.append(f"manifest selected_ids 缺失条目：{', '.join(missing)}")
        if extra:
            errs.append(f"manifest selected_ids 存在多余/错配条目：{', '.join(extra)}")
    return errs


def _extract_anchor_items(question_part: str) -> list[tuple[str, tuple[str, str] | None, str]]:
    lines = question_part.split("\n")
    anchor_lines: list[tuple[int, str]] = []
    for line_idx, ln in enumerate(lines):
        m = ITEM_ANCHOR_RE.fullmatch(ln)
        if m:
            uid = m.group(1).replace("--&gt;", "-->")
            anchor_lines.append((line_idx, uid))

    headers: list[tuple[str, str] | None] = []
    block_starts: list[int] = []
    for line_idx, _ in anchor_lines:
        head_tuple: tuple[str, str] | None = None
        b_start = line_idx
        if line_idx > 0:
            hm = ITEM_HEADING_RE.fullmatch(lines[line_idx - 1])
            if hm:
                head_tuple = (hm.group(1), hm.group(2).strip())
                b_start = line_idx - 1
                if head_tuple[0] == "1":
                    probe = b_start - 1
                    while probe >= 0 and not lines[probe].strip():
                        probe -= 1
                    if probe >= 0 and SECTION_HEADING_RE.fullmatch(lines[probe].strip()):
                        b_start = probe
        headers.append(head_tuple)
        block_starts.append(b_start)

    result: list[tuple[str, tuple[str, str] | None, str]] = []
    for idx, (line_idx, uid) in enumerate(anchor_lines):
        body_start = line_idx + 1
        body_end = block_starts[idx + 1] if idx + 1 < len(anchor_lines) else len(lines)
        body = _norm_block("\n".join(lines[body_start:body_end]))
        result.append((uid, headers[idx], body))
    return result


def _extract_heading_items(question_part: str) -> list[tuple[tuple[str, str], str]]:
    lines = question_part.split("\n")
    heading_lines: list[tuple[int, tuple[str, str]]] = []
    for line_idx, ln in enumerate(lines):
        hm = ITEM_HEADING_RE.fullmatch(ln)
        if hm:
            heading_lines.append((line_idx, (hm.group(1), hm.group(2).strip())))

    block_starts: list[int] = []
    for line_idx, head_tuple in heading_lines:
        b_start = line_idx
        if head_tuple[0] == "1":
            probe = b_start - 1
            while probe >= 0 and not lines[probe].strip():
                probe -= 1
            if probe >= 0 and SECTION_HEADING_RE.fullmatch(lines[probe].strip()):
                b_start = probe
        block_starts.append(b_start)

    result: list[tuple[tuple[str, str], str]] = []
    for idx, (line_idx, head_tuple) in enumerate(heading_lines):
        body_start = line_idx + 1
        body_end = block_starts[idx + 1] if idx + 1 < len(heading_lines) else len(lines)
        body = _norm_block("\n".join(lines[body_start:body_end]))
        result.append((head_tuple, body))
    return result


def _validate_weekly_page_core(manifest: dict, page_text: str, *, include_structure: bool = True) -> list[str]:
    errs = _validate_manifest_structure(manifest) if include_structure else []
    norm_page = page_text.replace("\r\n", "\n").replace("\r", "\n")
    if ANSWER_DIVIDER not in norm_page:
        return errs + [f"缺少答案分隔标题：{ANSWER_DIVIDER}"]
    question_part_raw, _, _ = norm_page.partition(ANSWER_DIVIDER)
    question_part = re.sub(r"\n---\s*\Z", "", question_part_raw.rstrip())
    for hit in find_spoilers(question_part):
        errs.append(f"题面区泄露答案/诊断字段：{hit}")

    raw_sections = manifest.get("sections")
    sections = raw_sections if isinstance(raw_sections, dict) else {}
    section_uids: list[str] = []
    expected_items: list[tuple[str, str, str]] = []
    expected_headings: list[tuple[str, str]] = []
    for arr in sections.values():
        if not isinstance(arr, list):
            continue
        for idx, item in enumerate(arr, 1):
            if not isinstance(item, dict):
                continue
            uid = "" if item.get("uid") is None else str(item.get("uid")).strip()
            title = "" if item.get("title") is None else str(item.get("title")).strip()
            if uid:
                section_uids.append(uid)
            expected_headings.append((str(idx), title))
            expected_items.append((str(idx), uid, _norm_block(str(item.get("prompt") or ""))))

    for idx_s, uid, exp_prompt in expected_items:
        for hit in find_spoilers(exp_prompt):
            errs.append(f"manifest 第 {idx_s} 题（{uid}）题干泄露答案/诊断字段：{hit}")

    anchor_items = _extract_anchor_items(question_part)
    found_uids = [uid for uid, _, _ in anchor_items]
    use_anchors = bool(anchor_items) or manifest.get("schema") == "kaoyan-weekly-review-v3"
    if use_anchors:
        if found_uids != section_uids:
            missing_on_page = sorted(set(section_uids) - set(found_uids))
            extra_on_page = sorted(set(found_uids) - set(section_uids))
            if missing_on_page:
                errs.append(f"题面区缺失锚点条目：{', '.join(missing_on_page)}")
            if extra_on_page:
                errs.append(f"题面区存在多余锚点条目：{', '.join(extra_on_page)}")
            if len(found_uids) != len(set(found_uids)):
                errs.append("题面区存在重复锚点条目")
            if not missing_on_page and not extra_on_page and len(found_uids) == len(set(found_uids)):
                errs.append("题面区锚点顺序与 manifest 不一致")
        else:
            for (idx_s, uid, exp_prompt), (_, _, actual_body) in zip(expected_items, anchor_items):
                if not exp_prompt:
                    errs.append(f"manifest 第 {idx_s} 题（{uid}）题干为空")
                elif not actual_body:
                    errs.append(f"题面区第 {idx_s} 题（{uid}）正文为空")
                elif actual_body != exp_prompt:
                    errs.append(f"题面区第 {idx_s} 题（{uid}）正文与 manifest 题干不一致")

        found_headings = [h for _, h, _ in anchor_items if h is not None]
        if len(found_headings) != len(anchor_items) or found_headings != expected_headings:
            errs.append(f"题面区条目标题数量或顺序与 manifest 不一致（期望 {len(expected_headings)} 条，实际 {len(found_headings)} 条）")
    else:
        heading_items = _extract_heading_items(question_part)
        found_headings = [h for h, _ in heading_items]
        if found_headings != expected_headings:
            errs.append(f"题面区条目标题数量或顺序与 manifest 不一致（期望 {len(expected_headings)} 条，实际 {len(found_headings)} 条）")
        else:
            for (idx_s, uid, exp_prompt), (_, actual_body) in zip(expected_items, heading_items):
                if not exp_prompt:
                    errs.append(f"manifest 第 {idx_s} 题（{uid}）题干为空")
                elif not actual_body:
                    errs.append(f"题面区第 {idx_s} 题（{uid}）正文为空")
                elif actual_body != exp_prompt:
                    errs.append(f"题面区第 {idx_s} 题（{uid}）正文与 manifest 题干不一致")
    return errs
# === END_SHARED_BLOCK: weekly_spoiler_validation ===


# === SHARED_BLOCK: advance_rule ===
def _may_advance(*, correct: bool, independent: bool, first_today: bool, due: bool) -> bool:
    """Whether an answer may move the next review further out; a miss is scheduled by the caller at once."""
    return correct and independent and first_today and due
# === END_SHARED_BLOCK: advance_rule ===
