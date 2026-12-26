#!/usr/bin/env python3
"""Pure-local, pluggable-subject weekly review generator and validator.

Stdlib only. Zero Notion dependencies. Zero hardcoded personal paths.
Reads local stores produced by:
  - kaoyan-math-review  (记录快照.json or 数学*.csv + 正文/题干/*.md + 正文/错题/*.md)
  - kaoyan-vocab        (vocab.csv)
  - kaoyan-reading      (errors.csv + attempts.csv)
  - kaoyan-politics     (questions.csv)
  - kaoyan-major-recite (recite-store.json)
  - kaoyan-writing      (records.csv, reported informational only in inspect-local)

Subcommands:
  inspect-local [--config <json>] [--format json|text]
  plan          [--config <json>] [--output <file>] [--format json|text]
  build         [--config <json>] --output-dir <dir> [--plan <file>]
  validate      --manifest <file> --page <file>
  self-test
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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

DEFAULT_MATH_MODULE_QUOTAS = {
    "高等数学": 5,
    "线性代数": 5,
}
DEFAULT_QUOTAS = {
    "math_modules": dict(DEFAULT_MATH_MODULE_QUOTAS),
    "vocab": 20,
    "reading_passages": 1,
    "politics": 10,
    "major": 1,
}
DEFAULT_ENABLED = ["math", "vocab", "reading", "politics", "major"]

LEGACY_MATH_QUOTA_KEYS = {
    "math_calculus": "高等数学",
    "math_linear_algebra": "线性代数",
    "math_probability": "概率论与数理统计",
}

# >>> SHARED: weekly_spoiler_validation >>>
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
        found_headings = [(m.group(1), m.group(2).strip()) for m in ITEM_HEADING_RE.finditer(question_part)]
        if found_headings != expected_headings:
            errs.append(f"题面区条目标题数量或顺序与 manifest 不一致（期望 {len(expected_headings)} 条，实际 {len(found_headings)} 条）")
    return errs
# <<< SHARED: weekly_spoiler_validation <<<
ISO_DATE_RE = _WEEKLY_ISO_DATE_RE

MASTERY_RANK = {
    "D｜结构缺失": 0,
    "C｜被动理解": 1,
    "B｜基本掌握但不稳定": 2,
    "A｜稳定掌握": 9,
}
VOCAB_RANK = {"新词": 0, "模糊": 1, "基本掌握": 2, "已熟练": 9}
MAJOR_RATINGS = {"忘记": 3, "有问题": 2, "模糊": 1, "熟练": 0}


def clean(val: Any) -> str:
    return "" if val is None else str(val).strip()


def normalize_math_module(raw: str) -> str:
    return _canon_math_module(clean(raw))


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


def _load_profile_file(explicit: str | None) -> tuple[dict[str, Any], Path] | None:
    cfg, path, _ = _load_profile_with_origin(explicit)
    if cfg is None or path is None:
        return None
    return cfg, path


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


def today_in_tz(now_arg: str | None, tz_name: str = "Asia/Shanghai") -> date:
    if now_arg:
        return date.fromisoformat(now_arg.strip()[:10])
    tz = _resolve_tz(tz_name)
    if tz is not None:
        return datetime.now(timezone.utc).astimezone(tz).date()
    return date.today()


def now_hhmmss(tz_name: str = "Asia/Shanghai") -> str:
    tz = _resolve_tz(tz_name)
    if tz is not None:
        return datetime.now(timezone.utc).astimezone(tz).strftime("%H%M%S")
    return datetime.now(timezone(timedelta(hours=8))).strftime("%H%M%S")


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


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


def extract_strict_stem_block(md_text: str) -> str:
    """Allowlist-only extraction: ONLY text inside an explicit `## 原题` or `### 原题` block."""
    in_stem = False
    lines: list[str] = []
    for line in md_text.splitlines():
        stripped = line.strip()
        if not in_stem:
            if STRICT_STEM_HEADING_RE.match(stripped):
                in_stem = True
            continue
        if re.match(r"^\s*#{1,6}\s", line) or has_spoiler(line):
            break
        lines.append(line)
    candidate = "\n".join(lines).strip()
    if candidate and has_spoiler(candidate):
        return ""
    return candidate


def extract_math_stem(store_dir: Path, ident: str, row: dict[str, Any], all_idents: set[str] | list[str] | None = None) -> str:
    """Strict independent stem allowlist; never filters review bodies backwards."""
    stem_file = resolve_existing_body_path(store_dir / "正文" / "题干", ident, all_idents)
    if stem_file is not None:
        txt = stem_file.read_text(encoding="utf-8-sig").strip()
        if txt and not has_spoiler(txt):
            return txt
    row_stem = clean(row.get("题干"))
    if row_stem and not has_spoiler(row_stem):
        return row_stem
    body_path = resolve_existing_body_path(store_dir / "正文" / "错题", ident, all_idents)
    if body_path is not None:
        strict = extract_strict_stem_block(body_path.read_text(encoding="utf-8-sig"))
        if strict:
            return strict
    title = clean(row.get("题目")) or clean(row.get("题号")) or ident
    return f"重做原题：{title}（暂未提取到独立纯题干，请对照本地错题来源页）。"


def _parse_quotas(raw_quotas: dict[str, Any], base_quotas: dict[str, Any]) -> dict[str, Any]:
    out = {
        "math_modules": dict(base_quotas["math_modules"]),
        "vocab": int(base_quotas["vocab"]),
        "reading_passages": int(base_quotas["reading_passages"]),
        "politics": int(base_quotas["politics"]),
        "major": int(base_quotas["major"]),
    }
    if not isinstance(raw_quotas, dict):
        return out
    if isinstance(raw_quotas.get("math_modules"), dict):
        out["math_modules"] = {normalize_math_module(k): max(0, int(v)) for k, v in raw_quotas["math_modules"].items()}
    for k, v in raw_quotas.items():
        if k == "math_modules":
            continue
        if k in LEGACY_MATH_QUOTA_KEYS:
            mod_name = LEGACY_MATH_QUOTA_KEYS[k]
            out["math_modules"][mod_name] = max(0, int(v))
        elif k in out:
            out[k] = max(0, int(v))
    return out


def resolve_config(args: argparse.Namespace) -> dict[str, Any]:
    loaded = _load_profile_file(getattr(args, "config", None))
    cfg = loaded[0] if loaded else {}
    cfg_base = loaded[1].parent if loaded else Path.cwd()
    tz_name = str(cfg.get("timezone") or "Asia/Shanghai")

    def resolve_path(raw: str | None) -> Path | None:
        if not raw:
            return None
        p = Path(raw).expanduser()
        return p if p.is_absolute() else (cfg_base / p).resolve()

    paths_cfg = cfg.get("paths") or {}
    weekly_cfg = cfg.get("weekly_review") or {}

    has_top_subjects = "enabled_subjects" in cfg and isinstance(cfg["enabled_subjects"], list)
    top_subjects = {str(s).strip() for s in cfg["enabled_subjects"]} if has_top_subjects else None
    if "enabled_modules" in weekly_cfg and isinstance(weekly_cfg["enabled_modules"], list):
        requested = {str(s).strip() for s in weekly_cfg["enabled_modules"]}
        if top_subjects is not None:
            out_of_scope = sorted((requested - {"writing"}) - top_subjects)
            if out_of_scope:
                print(
                    f"[WARN] weekly_review.enabled_modules 包含未启用科目（{','.join(out_of_scope)}），已按 enabled_subjects 限制范围。",
                    file=sys.stderr,
                )
            enabled = requested & top_subjects
        else:
            enabled = requested
    else:
        enabled = set(top_subjects) if top_subjects is not None else set(DEFAULT_ENABLED)
    # writing is tracked as informational in inspect-local unless explicitly pulled
    enabled_for_quiz = enabled - {"writing"}
    writing_enabled = ("writing" in top_subjects) if top_subjects is not None else False

    quotas = _parse_quotas(weekly_cfg.get("quotas") or {}, DEFAULT_QUOTAS)
    if getattr(args, "quotas", None):
        quotas = _parse_quotas(json.loads(args.quotas), quotas)

    cooldown_days = args.cooldown_days if getattr(args, "cooldown_days", None) is not None else int(weekly_cfg.get("cooldown_days", 14))

    def pick(cli_val: str | None, env_keys: tuple[str, ...], cfg_key: str) -> Path | None:
        if cli_val:
            return Path(cli_val).expanduser().resolve()
        for ek in env_keys:
            if os.environ.get(ek):
                return Path(os.environ[ek]).expanduser().resolve()
        return resolve_path(paths_cfg.get(cfg_key))

    major_store = pick(getattr(args, "major_store", None), ("KAOYAN_MAJOR_DATA_DIR",), "major_store") if "major" in enabled_for_quiz else None
    if major_store and major_store.is_dir():
        major_store = major_store / "recite-store.json"

    writing_store = (
        pick(getattr(args, "writing_dir", None), ("KAOYAN_WRITING_DATA_DIR", "WRITING_DATA_DIR"), "writing_dir")
        if (writing_enabled or (top_subjects is None and (getattr(args, "writing_dir", None) or os.environ.get("KAOYAN_WRITING_DATA_DIR") or os.environ.get("WRITING_DATA_DIR") or paths_cfg.get("writing_dir"))))
        else None
    )

    output_dir = getattr(args, "output_dir", None)
    out_resolved = Path(output_dir).expanduser().resolve() if output_dir else (resolve_path(paths_cfg.get("weekly_output_dir")) or (Path.cwd() / "weekly-reviews"))

    ep = cfg.get("exam_profile") or {}
    raw_math_exam = clean(ep.get("math"))
    math_exam = MATH_EXAM_ALIASES.get(raw_math_exam, raw_math_exam) if raw_math_exam else ""
    raw_en_exam = clean(ep.get("english"))
    en_exam = EN_EXAM_ALIASES.get(raw_en_exam, raw_en_exam) if raw_en_exam else ""
    cli_filter = getattr(args, "filter_current_exam", None)
    filter_current_exam = bool(cli_filter) if cli_filter is not None else bool(weekly_cfg.get("filter_current_exam", False))

    return {
        "enabled": enabled_for_quiz,
        "writing_enabled": writing_enabled,
        "exam_profile": {
            "math": math_exam or None,
            "english": en_exam or None,
            "major_name": clean(ep.get("major_name")) or None,
            "school": clean(ep.get("school")) or None,
            "target_year": ep.get("target_year"),
        },
        "filter_current_exam": filter_current_exam,
        "timezone": tz_name,
        "quotas": quotas,
        "cooldown_days": max(0, cooldown_days),
        "output_dir": out_resolved,
        "stores": {
            "math": pick(getattr(args, "math_dir", None), ("KAOYAN_MATH_DATA_DIR",), "math_dir") if "math" in enabled_for_quiz else None,
            "vocab": pick(getattr(args, "vocab_dir", None), ("KAOYAN_VOCAB_DATA_DIR",), "vocab_dir") if "vocab" in enabled_for_quiz else None,
            "reading": pick(getattr(args, "reading_dir", None), ("KAOYAN_READING_DATA_DIR",), "reading_dir") if "reading" in enabled_for_quiz else None,
            "writing": writing_store,
            "politics": pick(getattr(args, "politics_dir", None), ("KAOYAN_POLITICS_DATA_DIR",), "politics_dir") if "politics" in enabled_for_quiz else None,
            "major": major_store,
        },
    }


def _bucket_to_module(bucket_key: str) -> str:
    if bucket_key.startswith("math:"):
        return "math"
    if bucket_key == "reading_passages":
        return "reading"
    return bucket_key


def _validate_generated_date(raw: Any) -> str:
    if not isinstance(raw, str) or not ISO_DATE_RE.fullmatch(raw):
        raise ValueError(f"generated_date 格式无效：{raw!r}（需为严格 YYYY-MM-DD）")
    try:
        date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"generated_date 不是有效日历日期：{raw!r}") from exc
    return raw


def load_cooldown_ids(output_dir: Path, ref_date: date, cooldown_days: int) -> set[str]:
    ids: set[str] = set()
    if cooldown_days <= 0 or not output_dir.is_dir():
        return ids
    cutoff = ref_date - timedelta(days=cooldown_days)
    for mp in sorted(output_dir.glob("manifest-*.json")):
        if not FORMAL_MANIFEST_RE.match(mp.name):
            continue
        try:
            data = json.loads(mp.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARN] 跳过损坏的周练清单 {mp.name}（不计入冷却）：{exc}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            print(f"[WARN] 跳过无效周练清单 {mp.name}（不计入冷却）：根对象不是 JSON 字典", file=sys.stderr)
            continue
        if data.get("artifact_kind") == "plan":
            continue
        try:
            gen_date = date.fromisoformat(_validate_generated_date(data.get("generated_date")))
        except ValueError:
            print(f"[WARN] 跳过无效周练清单 {mp.name}（不计入冷却）：generated_date 无效", file=sys.stderr)
            continue
        val_errs = _validate_manifest_structure(data)
        suf = mp.name.removeprefix("manifest-").removesuffix(".json")
        page_path = output_dir / f"weekly-review-{suf}.md"
        if not val_errs:
            if not page_path.is_file():
                val_errs = [f"缺少配对卷页：{page_path.name}"]
            else:
                try:
                    page_txt = page_path.read_text(encoding="utf-8-sig")
                    if ANSWER_DIVIDER not in page_txt.replace("\r\n", "\n").replace("\r", "\n"):
                        val_errs = [f"配对卷页缺少答案分隔标题：{page_path.name}"]
                except (OSError, UnicodeDecodeError) as exc:
                    val_errs = [f"卷页读取失败：{exc}"]
        if val_errs:
            print(f"[WARN] 跳过异常周练清单 {mp.name}（不计入冷却）：{val_errs[0]}", file=sys.stderr)
            continue
        if cutoff < gen_date <= ref_date:
            for item in data["selected_ids"]:
                ids.add(_normalize_uid(str(item)))
    return ids


def load_math(store_dir: Path | None) -> tuple[str, list[dict[str, Any]]]:
    if not store_dir or not store_dir.is_dir():
        return "unavailable", []
    rows: list[dict[str, Any]] = []
    snap_path = store_dir / "记录快照.json"
    if snap_path.is_file():
        snap = json.loads(snap_path.read_text(encoding="utf-8-sig"))
        for table in snap.get("tables", []):
            for r in table.get("rows", []):
                row = dict(r)
                row["_table"] = table.get("name", "")
                rows.append(row)
    else:
        for fn in ("数学错题复盘记录.csv", "数学真题错题复盘记录.csv", "数学模拟卷错题复盘记录.csv"):
            for r in read_csv_rows(store_dir / fn):
                r["_table"] = fn.removesuffix(".csv")
                rows.append(r)
    if not rows:
        return "empty", []
    all_idents = [clean(r.get("题目标识")).replace("\\|", "|") or clean(r.get("url")) for r in rows]
    all_idents = [x for x in all_idents if x]
    items: list[dict[str, Any]] = []
    for r in rows:
        ident = clean(r.get("题目标识")).replace("\\|", "|") or clean(r.get("url"))
        if not ident:
            continue
        module = normalize_math_module(clean(r.get("模块")))
        raw_exam = clean(r.get("卷种"))
        exam = MATH_EXAM_ALIASES.get(raw_exam, raw_exam) if raw_exam else "数学"
        mastery = clean(r.get("掌握等级"))
        if mastery == "A｜稳定掌握":
            continue
        recur = clean(r.get("重复状态"))
        prompt_text = extract_math_stem(store_dir, ident, r, all_idents)
        stem_path = resolve_existing_body_path(store_dir / "正文" / "题干", ident, all_idents)
        body_path = resolve_existing_body_path(store_dir / "正文" / "错题", ident, all_idents)
        source_ref = stem_path.name if stem_path else (body_path.name if body_path else clean(r.get("来源页")))
        items.append({
            "uid": f"math:{exam}|{ident}",
            "subject": f"math:{module}",
            "module_name": module,
            "exam": exam,
            "title": clean(r.get("题目")) or clean(r.get("题号")) or ident,
            "chapter": clean(r.get("章节")) or module,
            "prompt": prompt_text,
            "answer_note": f"卷种：{exam}；掌握等级：{mastery or '未标'}；历史诊断：{clean(r.get('核心诊断')) or '见本地错题正文'}；错误类型：{clean(r.get('错误类型')) or '未标'}。",
            "source_ref": source_ref,
            "sort_key": (0 if recur == "仍在重复" else 1, MASTERY_RANK.get(mastery, 3), clean(r.get("date:最近复盘:start")) or "0000-00-00", exam, ident),
        })
    return ("ok", items) if items else ("empty", [])


def load_vocab(store_dir: Path | None) -> tuple[str, list[dict[str, Any]]]:
    if not store_dir or not (store_dir / "vocab.csv").is_file():
        return "unavailable", []
    rows = read_csv_rows(store_dir / "vocab.csv")
    if not rows:
        return "empty", []
    items: list[dict[str, Any]] = []
    for r in rows:
        word = clean(r.get("word"))
        if not word:
            continue
        level = clean(r.get("level"))
        items.append({
            "uid": f"vocab:{word.lower()}",
            "subject": "vocab",
            "title": word,
            "pos": clean(r.get("pos")),
            "prompt": f"`{word}`" + (f"（{clean(r.get('pos'))}）" if clean(r.get("pos")) else ""),
            "answer_note": f"`{word}`：{clean(r.get('meaning'))}｜状态：{level or '未标'}｜易错：{clean(r.get('error_types')) or '无'}｜线索：{clean(r.get('mnemonic')) or clean(r.get('example')) or '无'}",
            "source_ref": clean(r.get("source")),
            "sort_key": (VOCAB_RANK.get(level, 3), clean(r.get("next_review")) or "9999-99-99", clean(r.get("updated_date")) or "0000-00-00", word.lower()),
        })
    return ("ok", items) if items else ("empty", [])


def load_reading(store_dir: Path | None) -> tuple[str, list[dict[str, Any]]]:
    if not store_dir or not (store_dir / "errors.csv").is_file():
        return "unavailable", []
    rows = read_csv_rows(store_dir / "errors.csv")
    if not rows:
        return "empty", []
    grouped: dict[tuple[str, str, str, str, str], list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        exam = clean(r.get("exam")) or "待确认"
        key = (exam, clean(r.get("year")), clean(r.get("module")), clean(r.get("unit")), clean(r.get("variant")))
        grouped[key].append(r)
    items: list[dict[str, Any]] = []
    for key, grp in grouped.items():
        exam, year, module, unit, variant = key
        prefix = {"en1": "英一 ", "en2": "英二 "}.get(exam, "")
        label = f"{prefix}{year} {module} {unit}" + (f"（{variant}）" if variant else "")
        unresolved = sum(1 for g in grp if clean(g.get("redo_status")) in {"未重做", "重做仍错"})
        qnums = ", ".join(clean(g.get("item")) for g in grp)
        lessons = "；".join(f"第{clean(g.get('item'))}题：{clean(g.get('lesson'))}" for g in grp if clean(g.get("lesson")))
        last_date = max((clean(g.get("date")) for g in grp), default="0000-00-00")
        uid = f"reading:{'|'.join(key)}"
        items.append({
            "uid": uid,
            "subject": "reading_passages",
            "exam": exam,
            "title": label,
            "prompt": f"限时重练 **{label}**（重点关注题号：{qnums}，请对照个人真题原卷作答）。",
            "answer_note": f"{label}｜待复盘 {unresolved}/{len(grp)} 题｜历史要点：{lessons or '见 errors.csv'}",
            "source_ref": clean(grp[0].get("review_page")),
            "sort_key": (0 if unresolved > 0 else 1, -unresolved, last_date, uid),
        })
    return ("ok", items) if items else ("empty", [])


def load_writing_info(store_dir: Path | None) -> dict[str, Any]:
    if not store_dir or not (store_dir / "records.csv").is_file():
        return {"status": "unavailable", "count": 0, "note": "informational-only"}
    rows = read_csv_rows(store_dir / "records.csv")
    return {"status": "ok" if rows else "empty", "count": len(rows), "note": "informational-only"}


def load_politics(store_dir: Path | None) -> tuple[str, list[dict[str, Any]]]:
    if not store_dir:
        return "unavailable", []
    q_path = (store_dir / "data" / "questions.csv") if (store_dir / "data" / "questions.csv").is_file() else (store_dir / "questions.csv")
    if not q_path.is_file():
        return "unavailable", []
    rows = read_csv_rows(q_path)
    if not rows:
        return "empty", []
    items: list[dict[str, Any]] = []
    for r in rows:
        qid = clean(r.get("question_id"))
        if not qid:
            continue
        redo = clean(r.get("redo_status"))
        wrong_cnt = int(clean(r.get("wrong_count")) or "0")
        is_mock = clean(r.get("source_kind")) == "模拟题"
        q_text = clean(r.get("question_text"))
        title = (
            f"{clean(r.get('source_version'))} {clean(r.get('source'))} {clean(r.get('paper_no'))} {clean(r.get('qtype'))}第{clean(r.get('question_no'))}题"
            if is_mock
            else f"{clean(r.get('source'))} {clean(r.get('subject'))} {clean(r.get('source_chapter'))} {clean(r.get('qtype'))}第{clean(r.get('question_no'))}题"
        )
        prompt_text = q_text if q_text else f"重做 **{title}**（请对照对应习题册题面）。"
        spoilers = find_spoilers(f"{title}\n{prompt_text}")
        if spoilers:
            print(
                f"[WARN] 跳过政治题 {qid}（题面疑似混入答案/解析：{spoilers[0]}），以免污染周复盘题面区。",
                file=sys.stderr,
            )
            continue
        items.append({
            "uid": f"politics:{qid}",
            "subject": "politics",
            "title": title,
            "prompt": prompt_text,
            "answer_note": f"正确答案：{clean(r.get('correct_answer'))}｜原错因：{clean(r.get('root_cause')) or '无'}｜教训：{clean(r.get('lesson')) or '无'}｜章节：{clean(r.get('mapped_unit'))}",
            "source_ref": qid,
            "sort_key": (0 if redo == "重做仍错" else (1 if redo == "未重做" else 2), 0 if is_mock else 1, -wrong_cnt, clean(r.get("last_seen")) or "0000-00-00", qid),
        })
    return ("ok", items) if items else ("empty", [])


def load_major(store_path: Path | None, ref_date: date) -> tuple[str, list[dict[str, Any]]]:
    if not store_path or not store_path.is_file():
        return "unavailable", []
    data = json.loads(store_path.read_text(encoding="utf-8-sig"))
    questions = data.get("questions", {})
    if not questions:
        return "empty", []
    replaced = {e.get("supersedes") for e in data.get("events", []) if e.get("supersedes")}
    ev_by_q: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in data.get("events", []):
        if e.get("id") not in replaced:
            ev_by_q[e["qid"]].append(e)
    items: list[dict[str, Any]] = []
    for qid, q in questions.items():
        if q.get("state") in {"暂停", "待核对"}:
            continue
        evs = ev_by_q.get(qid, [])
        prob_days = len({e["date"] for e in evs if e.get("rating") != "熟练"})
        worst_recent = max((MAJOR_RATINGS.get(e.get("rating", ""), 0) for e in evs), default=0)
        title_text = clean(q.get("title")) or qid
        prompt_text = f"**{title_text}**（{clean(q.get('chapter'))}｜{clean(q.get('kind'))}）\n\n{clean(q.get('question'))}"
        spoilers = find_spoilers(f"{title_text}\n{prompt_text}")
        if spoilers:
            print(
                f"[WARN] 跳过专业课题 {qid}（题面疑似混入答案/解析：{spoilers[0]}），以免污染周复盘题面区。",
                file=sys.stderr,
            )
            continue
        items.append({
            "uid": f"major:{qid}",
            "question_id": qid,
            "answer_version": q.get("version"),
            "subject": "major",
            "title": title_text,
            "prompt": prompt_text,
            "answer_note": f"参考答案：{clean(q.get('answer')) or '未录'}｜来源：{clean(q.get('url')) or clean(q.get('source_page'))}",
            "source_ref": clean(q.get("url")) or qid,
            "sort_key": (-prob_days, -worst_recent, q.get("changed_on", ref_date.isoformat()), qid),
        })
    return ("ok", items) if items else ("empty", [])


def collect_inventory(cfg: dict[str, Any], ref_date: date) -> dict[str, Any]:
    enabled = cfg["enabled"]
    loaders = {
        "math": lambda: load_math(cfg["stores"]["math"]),
        "vocab": lambda: load_vocab(cfg["stores"]["vocab"]),
        "reading": lambda: load_reading(cfg["stores"]["reading"]),
        "politics": lambda: load_politics(cfg["stores"]["politics"]),
        "major": lambda: load_major(cfg["stores"]["major"], ref_date),
    }
    inventory: dict[str, Any] = {}
    for name, fn in loaders.items():
        if name not in enabled:
            inventory[name] = {"status": "disabled", "count": 0, "items": []}
            continue
        status, items = fn()
        if cfg.get("filter_current_exam") and status == "ok":
            ep = cfg.get("exam_profile") or {}
            if name == "math" and ep.get("math"):
                items = [it for it in items if MATH_EXAM_ALIASES.get(clean(it.get("exam")), clean(it.get("exam"))) == ep["math"]]
            elif name == "reading" and ep.get("english"):
                items = [it for it in items if EN_EXAM_ALIASES.get(clean(it.get("exam")), clean(it.get("exam"))) == ep["english"]]
            if not items:
                status = "empty"
        inventory[name] = {"status": status, "count": len(items), "items": items}
    return inventory


def make_plan(cfg: dict[str, Any], ref_date: date) -> dict[str, Any]:
    inventory = collect_inventory(cfg, ref_date)
    cooldown = load_cooldown_ids(cfg["output_dir"], ref_date, cfg["cooldown_days"])
    quotas = cfg["quotas"]
    math_quotas = dict(quotas["math_modules"])

    by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for mod in ("math", "vocab", "reading", "politics", "major"):
        for item in inventory[mod]["items"]:
            by_bucket[item["subject"]].append(item)

    sections: dict[str, list[dict[str, Any]]] = {}
    selected_ids: list[str] = []
    skipped_cooldown = 0

    # Math buckets: iterate configured modules first, then any discovered math modules with default quota 3 if absent
    math_modules_seen = list(dict.fromkeys(list(math_quotas.keys()) + sorted(k.removeprefix("math:") for k in by_bucket if k.startswith("math:"))))
    bucket_order: list[tuple[str, str, int]] = []
    for mod_name in math_modules_seen:
        bkey = f"math:{mod_name}"
        q_limit = math_quotas[mod_name] if mod_name in math_quotas else 3
        bucket_order.append((bkey, mod_name, max(0, int(q_limit))))

    for bkey, label, q_limit in [
        ("vocab", "英语难词（英译汉辨认）", max(0, int(quotas.get("vocab", 0)))),
        ("reading_passages", "英语阅读 / 完形 / 新题型 / 翻译", max(0, int(quotas.get("reading_passages", 0)))),
        ("politics", "政治选择题", max(0, int(quotas.get("politics", 0)))),
        ("major", "专业课主观题 / 背诵抽查", max(0, int(quotas.get("major", 0)))),
    ]:
        bucket_order.append((bkey, label, q_limit))

    section_labels: dict[str, str] = {}
    for bucket, label, q_limit in bucket_order:
        if q_limit <= 0 and bucket not in by_bucket:
            continue
        section_labels[bucket] = label
        candidates = sorted(by_bucket.get(bucket, []), key=lambda x: x["sort_key"])
        fresh = [c for c in candidates if c["uid"] not in cooldown]
        skipped_cooldown += len(candidates) - len(fresh)
        chosen = fresh[:q_limit]
        sections[bucket] = [{k: v for k, v in c.items() if k != "sort_key"} for c in chosen]
        selected_ids.extend(c["uid"] for c in chosen)

    ep = cfg.get("exam_profile") or {}
    includes_other_exams = False
    for b_items in sections.values():
        for it in b_items:
            if it.get("subject", "").startswith("math:") and ep.get("math"):
                it_ex = MATH_EXAM_ALIASES.get(clean(it.get("exam")), clean(it.get("exam")))
                if it_ex and it_ex != ep["math"]:
                    includes_other_exams = True
            elif it.get("subject") == "reading_passages" and ep.get("english"):
                it_ex = EN_EXAM_ALIASES.get(clean(it.get("exam")), clean(it.get("exam")))
                if it_ex and it_ex != ep["english"]:
                    includes_other_exams = True
    skipped_modules = [k for k, v in inventory.items() if v["status"] in {"empty", "unavailable"}]

    return {
        "schema": "kaoyan-weekly-review-v3",
        "artifact_kind": "plan",
        "generated_date": ref_date.isoformat(),
        "exam_profile": ep,
        "filter_current_exam": bool(cfg.get("filter_current_exam", False)),
        "includes_other_exams": includes_other_exams,
        "skipped_modules": skipped_modules,
        "cooldown_days": cfg["cooldown_days"],
        "skipped_in_cooldown": skipped_cooldown,
        "status_by_module": {k: {"status": v["status"], "available": v["count"]} for k, v in inventory.items()},
        "quotas": quotas,
        "section_labels": section_labels,
        "sections": sections,
        "selected_ids": selected_ids,
        "total_selected": len(selected_ids),
    }


def _ordered_buckets(plan: dict[str, Any]) -> list[tuple[str, str]]:
    labels = plan.get("section_labels") or {}
    return [(b, labels.get(b, b)) for b in plan.get("sections", {}).keys()]


def render_page(plan: dict[str, Any]) -> str:
    lines = [
        f"# 考研周复盘练习（{plan['generated_date']}）",
        "",
        f"> 本页共选出 {plan['total_selected']} 项，冷却窗口 {plan['cooldown_days']} 天（已跳过冷却期内 {plan['skipped_in_cooldown']} 项）。作答前请勿翻至文末答案区。",
        "",
    ]
    ordered = _ordered_buckets(plan)
    section_idx = 0
    for bucket, heading in ordered:
        items = plan["sections"].get(bucket, [])
        if not items:
            continue
        section_idx += 1
        lines.append(f"## {section_idx}. {heading}（{len(items)} 项）")
        lines.append("")
        for idx, item in enumerate(items, 1):
            safe_uid = clean(item.get("uid")).replace("-->", "--&gt;")
            lines.append(f"### {idx}. {item['title']}")
            lines.append(f"<!-- kaoyan-item: {safe_uid} -->")
            lines.append("")
            lines.append(item["prompt"])
            lines.append("")
    if plan["total_selected"] == 0:
        lines.append("当前没有符合条件的待练条目（请检查本地数据目录或冷却期设置）。")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(ANSWER_DIVIDER)
    lines.append("")
    for bucket, heading in ordered:
        items = plan["sections"].get(bucket, [])
        if not items:
            continue
        lines.append(f"### {heading}")
        lines.append("")
        for idx, item in enumerate(items, 1):
            lines.append(f"{idx}. **{item['title']}**：{item['answer_note']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def validate_pair(manifest: dict[str, Any], page_text: str) -> list[str]:
    return _validate_weekly_page_core(manifest, page_text, include_structure=True)


def write_build_pair(
    out_dir: Path,
    day_str: str,
    page_text: str,
    plan: dict[str, Any],
    tz_name: str = "Asia/Shanghai",
    stamp_override: str | None = None,
) -> tuple[Path, Path]:
    day_str = _validate_generated_date(day_str)
    stamp = stamp_override if stamp_override is not None else now_hhmmss(tz_name)
    if not isinstance(stamp, str) or not re.fullmatch(r"[0-9A-Za-z_-]*", stamp):
        raise ValueError(f"时间戳后缀格式无效：{stamp!r}")
    out_root = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    suffixes = ["", f"-{stamp}"] + [f"-{stamp}-{n:02d}" for n in range(1, 10000)]
    for suffix in suffixes:
        page_path = out_dir / f"weekly-review-{day_str}{suffix}.md"
        manifest_path = out_dir / f"manifest-{day_str}{suffix}.json"
        if not page_path.resolve().is_relative_to(out_root) or not manifest_path.resolve().is_relative_to(out_root):
            raise ValueError(f"输出路径越界（不在 {out_root} 内）：{page_path}, {manifest_path}")
        created: list[Path] = []
        try:
            try:
                page_fh = page_path.open("x", encoding="utf-8", newline="")
                created.append(page_path)
            except FileExistsError:
                continue
            try:
                manifest_fh = manifest_path.open("x", encoding="utf-8", newline="")
                created.append(manifest_path)
            except FileExistsError:
                page_fh.close()
                page_path.unlink(missing_ok=True)
                continue
            with page_fh, manifest_fh:
                built_manifest = dict(plan)
                built_manifest["artifact_kind"] = "build"
                page_fh.write(page_text)
                manifest_fh.write(json.dumps(built_manifest, ensure_ascii=False, indent=2) + "\n")
            return page_path, manifest_path
        except BaseException:
            for p in created:
                p.unlink(missing_ok=True)
            raise
    raise RuntimeError(f"无法为 {day_str} 分配唯一周练文件名")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")


def run_self_test() -> int:
    base = Path(os.environ.get("KAOYAN_WEEKLY_REVIEW_TEST_ROOT") or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as td:
        root = Path(td)
        # 1. Synthetic Math store (calculus, linear algebra, probability, mastered A, spoiler repro)
        math_dir = root / "math"
        (math_dir / "正文" / "错题").mkdir(parents=True)
        (math_dir / "正文" / "题干").mkdir(parents=True)
        # Strict allowlist test: explicit ## 原题 stops before next heading
        (math_dir / "正文" / "错题" / "2024~第1题.md").write_text(
            "### 原题\n\n计算极限 $\\lim_{x\\to 0} \\frac{\\sin x}{x}$。\n\n### 核心诊断\n\n不能提前看到这句。\n",
            encoding="utf-8",
        )
        # Exact Issue #2 P0-4 repro: review body has NO `原题` heading, only 作答记录 + **深讲** + #### 完整推导
        (math_dir / "正文" / "错题" / "2024~第2题.md").write_text(
            "### 作答记录｜2026-09-09\n**深讲**\n#### 完整推导\n求导后得函数在正半轴单调递增。\n",
            encoding="utf-8",
        )
        # Independent pure stem file wins over body file
        (math_dir / "正文" / "题干" / "2024~第5题.md").write_text(
            "设 $X \\sim P(\\lambda)$，求 $E(X^2)$。",
            encoding="utf-8",
        )
        (math_dir / "正文" / "错题" / "2024~第5题.md").write_text(
            "### 作答记录｜2026-09-09\n**深讲**\n#### 完整推导\n方差加均值平方。\n",
            encoding="utf-8",
        )
        snap = {
            "tables": [{
                "name": "数学错题复盘记录",
                "rows": [
                    {"题目": "高数极限题", "题号": "1", "题目标识": "2024|第1题", "卷种": "数学一", "模块": "高等数学", "章节": "极限", "错误类型": "计算错误", "核心诊断": "漏负号", "掌握等级": "C｜被动理解", "重复状态": "仍在重复", "date:最近复盘:start": "2026-10-01"},
                    {"题目": "高数单调题", "题号": "2", "题目标识": "2024|第2题", "卷种": "数学一", "模块": "高等数学", "章节": "导数", "错误类型": "思路缺失", "核心诊断": "未求导", "掌握等级": "D｜结构缺失", "重复状态": "首次出现", "date:最近复盘:start": "2026-10-02"},
                    {"题目": "线代特征值题", "题号": "3", "题目标识": "2024|第3题", "卷种": "数学一", "模块": "线性代数", "章节": "特征值", "错误类型": "条件遗漏", "核心诊断": "忘记对称性", "掌握等级": "B｜基本掌握但不稳定", "重复状态": "仍在重复", "date:最近复盘:start": "2026-10-03"},
                    {"题目": "已掌握题", "题号": "4", "题目标识": "2024|第4题", "卷种": "数学一", "模块": "高等数学", "章节": "导数", "错误类型": "", "核心诊断": "", "掌握等级": "A｜稳定掌握", "重复状态": "", "date:最近复盘:start": "2026-10-04"},
                    {"题目": "概率泊松题", "题号": "5", "题目标识": "2024|第5题", "卷种": "数学三", "模块": "概率统计", "章节": "数字特征", "错误类型": "公式混淆", "核心诊断": "忘加均值平方", "掌握等级": "C｜被动理解", "重复状态": "仍在重复", "date:最近复盘:start": "2026-10-05"},
                ],
            }]
        }
        write_json(math_dir / "记录快照.json", snap)

        # 2. Synthetic Vocab store
        vocab_dir = root / "vocab"
        vocab_dir.mkdir()
        (vocab_dir / "vocab.csv").write_text(
            "word,meaning,pos,level,error_types,source,mnemonic,example,next_review,review_count,added_date,updated_date\n"
            "obscure,晦涩的；不著名的,adj.,新词,熟词僻义,2024-T1,遮蔽→晦涩,,2026-10-01,0,2026-10-01,2026-10-01\n"
            "yield,产生；让步,v.,模糊,一词多义,2024-T2,产量→屈服,,2026-10-02,1,2026-10-01,2026-10-02\n",
            encoding="utf-8",
        )

        # 3. Synthetic Reading store with BOTH en1 and en2 for 2024 Text 1
        reading_dir = root / "reading"
        reading_dir.mkdir()
        (reading_dir / "errors.csv").write_text(
            "attempt_id,exam,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group\n"
            "a1,en1,2024,阅读,Text 1,,21,例证题,推理,表层冒充论点,做错,看错段,先找论点句,2026-10-01,未重做,reviews/en1-2024-t1.md,\n"
            "a2,en2,2024,阅读,Text 1,,21,细节题,定位,漏看限定,做错,漏看 only,圈限定词,2026-10-02,未重做,reviews/en2-2024-t1.md,\n",
            encoding="utf-8",
        )

        # 4. Synthetic Politics store
        pol_dir = root / "politics" / "data"
        pol_dir.mkdir(parents=True)
        (pol_dir / "questions.csv").write_text(
            "question_id,source_version,source,subject,source_chapter,qtype,question_no,mapped_unit,confirmed_concept,root_cause,performance,my_answer,correct_answer,lesson,first_seen,last_seen,attempt_count,wrong_count,redo_status,last_redo_date,evidence_paths,source_kind,paper_no,question_text,analysis,event_context\n"
            "模拟题|2027|卷A|第1套|多选|17,2027,卷A,马原,,多选,17,章节 · 马原 · 第二章,矛盾观,记忆不准,多选漏选,A,AC,区分同一性与斗争性,2026-10-01,2026-10-01,1,1,未重做,,photo.jpg,模拟题,第1套,题干：以下正确的是？,,\n",
            encoding="utf-8",
        )

        # 5. Synthetic Major store
        major_path = root / "major" / "recite-store.json"
        major_path.parent.mkdir()
        write_json(major_path, {
            "schema": 1,
            "questions": {
                "ITEM-1": {"title": "扩散第一定律", "chapter": "扩散", "kind": "简答/论述", "question": "写出菲克第一定律并说明适用条件。", "answer": "J=-D dC/dx，稳态扩散。", "url": "notes/ch05.md", "state": "待复习", "changed_on": "2026-10-01"},
                "ITEM-2": {"title": "暂停题", "chapter": "扩散", "kind": "简答/论述", "question": "不应出现。", "answer": "", "url": "", "state": "暂停", "changed_on": "2026-10-01"},
            },
            "events": [{"id": "b1:0", "qid": "ITEM-1", "date": "2026-10-02", "rating": "忘记", "complete": True}],
        })

        out_dir = root / "out"
        cfg_file = root / "profile.json"
        write_json(cfg_file, {
            "enabled_subjects": ["math", "vocab", "reading", "writing", "politics", "major"],
            "timezone": "Asia/Shanghai",
            "paths": {
                "math_dir": str(math_dir),
                "vocab_dir": str(vocab_dir),
                "reading_dir": str(reading_dir),
                "politics_dir": str(root / "politics"),
                "major_store": str(major_path),
                "weekly_output_dir": str(out_dir),
            },
            "weekly_review": {
                "cooldown_days": 14,
                "quotas": {
                    "math_modules": {"高等数学": 5, "线性代数": 5, "概率论与数理统计": 5},
                    "vocab": 20,
                    "reading_passages": 2,
                    "politics": 10,
                    "major": 1,
                },
            },
        })

        ns = argparse.Namespace(config=str(cfg_file), math_dir=None, vocab_dir=None, reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(out_dir), quotas=None, cooldown_days=14)
        cfg = resolve_config(ns)
        plan1 = make_plan(cfg, date(2026, 10, 5))
        # 2 calc + 1 la + 1 prob + 2 vocab + 2 reading (en1 + en2!) + 1 politics + 1 major = 10
        assert plan1["total_selected"] == 10, plan1
        assert "math:高等数学" in plan1["sections"] and "math:概率论与数理统计" in plan1["sections"]
        assert len(plan1["sections"]["math:概率论与数理统计"]) == 1
        assert len(plan1["sections"]["reading_passages"]) == 2
        assert "math:数学一|2024|第4题" not in plan1["selected_ids"]
        assert "major:ITEM-2" not in plan1["selected_ids"]

        page1 = render_page(plan1)
        q_part = page1.partition(ANSWER_DIVIDER)[0]
        assert "不能提前看到这句" not in q_part
        assert "求导后得函数在正半轴单调递增" not in q_part, "P0-4 spoiler leak!"
        assert "方差加均值平方" not in q_part
        assert "服从" not in q_part or "设 $X \\sim P(\\lambda)$" in q_part
        assert "obscure" in q_part
        errs = validate_pair(plan1, page1)
        assert not errs, errs

        # Verify validate_pair explicitly rejects the Issue #2 repro snippet
        bad_page = page1.replace("obscure", "#### 完整推导\n求导后得函数在正半轴单调递增。\nobscure", 1)
        bad_errs = validate_pair(plan1, bad_page)
        assert bad_errs, "validate_pair failed to catch leaked #### 完整推导!"

        write_json(out_dir / "manifest-2026-10-05.json", {**plan1, "artifact_kind": "build"})
        (out_dir / "weekly-review-2026-10-05.md").write_text(page1, encoding="utf-8", newline="")

        # Cooldown check: 3 days later all 10 should be skipped
        plan2 = make_plan(cfg, date(2026, 10, 8))
        assert plan2["total_selected"] == 0 and plan2["skipped_in_cooldown"] == 10, plan2

        # Partial-subject mode with legacy flat quotas
        partial_cfg = resolve_config(argparse.Namespace(config=None, math_dir=str(math_dir), vocab_dir=str(vocab_dir), reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(root / "out2"), quotas='{"math_calculus":1,"vocab":1}', cooldown_days=14))
        plan3 = make_plan(partial_cfg, date(2026, 10, 5))
        # 1 calc + 5 la (default) -> 1 item + 3 prob (discovered default) -> 1 item + 1 vocab = 4
        assert len(plan3["sections"]["math:高等数学"]) == 1
        assert len(plan3["sections"]["vocab"]) == 1
        assert plan3["status_by_module"]["reading"]["status"] == "unavailable"

        # Item 02 regression: catch "答案：B" / "答案: B", allow "求函数的解析式" / "空间解析几何" / "解答题"
        def _single_plan(uid: str, title: str, prompt: str, answer_note: str = "参考答案：B") -> dict[str, Any]:
            return {
                "schema": "kaoyan-weekly-review-v3",
                "generated_date": "2026-10-06",
                "cooldown_days": 14,
                "skipped_in_cooldown": 0,
                "section_labels": {"math:高等数学": "高等数学"},
                "sections": {"math:高等数学": [{"uid": uid, "subject": "math:高等数学", "title": title, "prompt": prompt, "answer_note": answer_note}]},
                "selected_ids": [uid],
                "total_selected": 1,
            }

        assert validate_pair(_single_plan("m:1", "求函数的解析式", "已知 $f(x+1)=x^2$，求 $f(x)$。"), render_page(_single_plan("m:1", "求函数的解析式", "已知 $f(x+1)=x^2$，求 $f(x)$。"))) == []
        for ok_title in ("空间解析几何", "2024数二解答题第17题"):
            ok_p = _single_plan("m:ok", ok_title, "计算该题。")
            assert validate_pair(ok_p, render_page(ok_p)) == [], ok_title
        for leaked_line in ("答案：B", "答案: B", "- 答案：B", "**答案**：B", "参考答案：B", "解：x=1"):
            lp = _single_plan("m:leak", "测试题", f"请选择。\n{leaked_line}")
            assert validate_pair(lp, render_page(lp)), f"missed spoiler: {leaked_line}"
        # Independent stem file and CSV stem with "答案：B" must fall back cleanly
        sp_dir = root / "math-spoiler-stem"
        (sp_dir / "正文" / "题干").mkdir(parents=True)
        (sp_dir / "正文" / "题干" / "s1.md").write_text("请选择正确项。\n答案：B", encoding="utf-8")
        assert "答案：B" not in extract_math_stem(sp_dir, "s1", {"题目": "题1", "题干": "另一题\n答案：C"})
        assert "答案：C" not in extract_math_stem(sp_dir, "s2", {"题目": "题2", "题干": "另一题\n答案：C"})
        # build --plan with leaked "答案：B" must reject with rc=1
        import subprocess
        bad_plan_file = root / "bad-plan.json"
        write_json(bad_plan_file, _single_plan("m:planleak", "测试题", "请选择。\n答案：B"))
        bp = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "build", "--plan", str(bad_plan_file), "--output-dir", str(root / "bad-out")], capture_output=True, text=True, encoding="utf-8")
        assert bp.returncode == 1 and not (root / "bad-out").exists(), bp.stdout + bp.stderr

        # Item 04 regression: missing/mismatched/duplicate selected_ids & dropped duplicate-title block
        base_p = _single_plan("m:A", "极限计算", "求极限。")
        base_page = render_page(base_p)
        p_empty = {**base_p, "selected_ids": []}
        assert validate_pair(p_empty, base_page), "empty selected_ids passed"
        p_wrong = {**base_p, "selected_ids": ["m:B"]}
        assert validate_pair(p_wrong, base_page), "mismatched selected_ids passed"
        p_dup = {**base_p, "selected_ids": ["m:A", "m:A"]}
        assert validate_pair(p_dup, base_page), "duplicate selected_ids passed"
        dup_title_p = {
            "schema": "kaoyan-weekly-review-v3",
            "generated_date": "2026-10-06",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"math:高等数学": "高等数学"},
            "sections": {"math:高等数学": [
                {"uid": "m:A", "subject": "math:高等数学", "title": "同名题", "prompt": "题干A", "answer_note": "答A"},
                {"uid": "m:B", "subject": "math:高等数学", "title": "同名题", "prompt": "题干B", "answer_note": "答B"},
            ]},
            "selected_ids": ["m:A", "m:B"],
            "total_selected": 2,
        }
        dup_title_page = render_page(dup_title_p)
        assert validate_pair(dup_title_p, dup_title_page) == []
        dropped_page = dup_title_page.replace("### 2. 同名题\n<!-- kaoyan-item: m:B -->\n\n题干B\n\n", "", 1)
        assert validate_pair(dup_title_p, dropped_page), "dropped duplicate-title item passed"

        # Item 05 regression: same-second exclusive naming, cooldown retention, pre-existing protection, error cleanup
        seq_dir = root / "seq-out"
        pa, pb, pc = _single_plan("m:seqA", "题A", "内容A"), _single_plan("m:seqB", "题B", "内容B"), _single_plan("m:seqC", "题C", "内容C")
        pairs = [write_build_pair(seq_dir, "2026-10-06", render_page(p), p, stamp_override="090000") for p in (pa, pb, pc)]
        assert len({p[0].name for p in pairs}) == 3 and len({p[1].name for p in pairs}) == 3
        for p_obj, (md_p, js_p) in zip((pa, pb, pc), pairs):
            assert validate_pair(p_obj, md_p.read_text(encoding="utf-8")) == []
            assert json.loads(js_p.read_text(encoding="utf-8"))["selected_ids"] == p_obj["selected_ids"]
        assert load_cooldown_ids(seq_dir, date(2026, 10, 7), 14) == {"m:seqA", "m:seqB", "m:seqC"}
        # Pre-existing file stays untouched and write failure cleans up only newly created files
        keep_before = pairs[0][0].read_text(encoding="utf-8")
        from unittest.mock import patch
        before_files = set(seq_dir.iterdir())
        try:
            with patch("json.dumps", side_effect=RuntimeError("simulated manifest write failure")):
                write_build_pair(seq_dir, "2026-10-06", render_page(pa), pa, stamp_override="090000")
            raise AssertionError("expected simulated failure")
        except RuntimeError:
            pass
        assert pairs[0][0].read_text(encoding="utf-8") == keep_before
        assert set(seq_dir.iterdir()) == before_files

        # Item 03 check: explicit empty enabled_modules=[] must NOT fall back to enabled_subjects
        empty_mod_cfg = root / "empty-mod-profile.json"
        write_json(empty_mod_cfg, {"enabled_subjects": ["math", "vocab"], "weekly_review": {"enabled_modules": []}})
        em_resolved = resolve_config(argparse.Namespace(config=str(empty_mod_cfg), math_dir=None, vocab_dir=None, reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(root / "em-out"), quotas=None, cooldown_days=14))
        assert em_resolved["enabled"] == set()

        # Issue #4 P2-4 regression: emptied or swapped prompt body fails validate_pair naming exact item
        emptied_page = dup_title_page.replace("题干A", "", 1)
        emp_errs = validate_pair(dup_title_p, emptied_page)
        assert any("m:A" in e and "正文为空" in e for e in emp_errs), emp_errs
        swapped_page = dup_title_page.replace("题干A", "__TMP__", 1).replace("题干B", "题干A", 1).replace("__TMP__", "题干B", 1)
        swp_errs = validate_pair(dup_title_p, swapped_page)
        assert any("m:A" in e and "不一致" in e for e in swp_errs), swp_errs

        # Issue #4 P1-2 regression: colliding legacy math idents separated by hashed filenames
        col_dir = root / "math-col"
        (col_dir / "正文" / "题干").mkdir(parents=True)
        (col_dir / "正文" / "题干" / body_name("book/a|第1题")).write_text("求 $x^2$ 的导数。", encoding="utf-8")
        (col_dir / "正文" / "题干" / body_name("book_a|第1题")).write_text("求 $x^3$ 的导数。", encoding="utf-8")
        write_json(col_dir / "记录快照.json", {
            "tables": [{"name": "数学错题复盘记录", "rows": [
                {"题目": "题A", "题号": "1", "题目标识": "book/a|第1题", "卷种": "数学二", "模块": "高等数学", "掌握等级": "C｜被动理解", "date:最近复盘:start": "2026-10-01"},
                {"题目": "题B", "题号": "1", "题目标识": "book_a|第1题", "卷种": "数学二", "模块": "高等数学", "掌握等级": "C｜被动理解", "date:最近复盘:start": "2026-10-02"},
            ]}]
        })
        st_col, col_items = load_math(col_dir)
        assert st_col == "ok" and len(col_items) == 2
        prompts_by_title = {it["title"]: it["prompt"] for it in col_items}
        assert "$x^2$" in prompts_by_title["题A"] and "$x^3$" in prompts_by_title["题B"], prompts_by_title

        # Issue #4 P1-4 regression: major manifest carries answer_version
        major_item = plan1["sections"]["major"][0]
        assert major_item.get("question_id") == "ITEM-1" and "answer_version" in major_item

        # Issue #4 Part II-5 regression: filter_current_exam filters math/reading while preserving cooldown isolation
        flt_cfg = root / "flt-profile.json"
        write_json(flt_cfg, {
            "enabled_subjects": ["math", "reading"],
            "exam_profile": {"math": "数学一", "english": "en2"},
            "paths": {"math_dir": str(math_dir), "reading_dir": str(reading_dir), "weekly_output_dir": str(root / "flt-out")},
            "weekly_review": {"filter_current_exam": True, "cooldown_days": 14, "quotas": {"math_modules": {"高等数学": 5, "线性代数": 5, "概率论与数理统计": 5}, "reading_passages": 2}},
        })
        flt_plan = make_plan(resolve_config(argparse.Namespace(config=str(flt_cfg), math_dir=None, vocab_dir=None, reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(root / "flt-out"), quotas=None, cooldown_days=14, filter_current_exam=None)), date(2026, 10, 5))
        assert flt_plan["filter_current_exam"] is True and flt_plan["includes_other_exams"] is False
        assert flt_plan["sections"].get("math:概率论与数理统计", []) == []  # was 数学三
        assert len(flt_plan["sections"]["reading_passages"]) == 1 and flt_plan["sections"]["reading_passages"][0]["exam"] == "en2"

        # Issue #8.3 regression: enabled_subjects caps weekly_review.enabled_modules, [] returns empty, disabled corrupt dirs never read
        trap_math = root / "trap-math"
        trap_math.mkdir()
        (trap_math / "记录快照.json").write_text("{corrupt", encoding="utf-8")
        cap_cfg = root / "cap-profile.json"
        write_json(cap_cfg, {
            "enabled_subjects": ["vocab"],
            "paths": {"math_dir": str(trap_math), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(root / "cap-out")},
            "weekly_review": {"enabled_modules": ["math", "vocab"], "cooldown_days": 14, "quotas": {"vocab": 5}},
        })
        cap_plan = make_plan(resolve_config(argparse.Namespace(config=str(cap_cfg), math_dir=None, vocab_dir=None, reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(root / "cap-out"), quotas=None, cooldown_days=14, filter_current_exam=None)), date(2026, 10, 5))
        assert cap_plan["status_by_module"]["math"]["status"] == "disabled"
        assert set(cap_plan["selected_ids"]) == {"vocab:obscure", "vocab:yield"}
        zero_cfg = root / "zero-profile.json"
        write_json(zero_cfg, {"enabled_subjects": [], "paths": {"math_dir": str(trap_math), "vocab_dir": str(vocab_dir)}})
        zero_plan = make_plan(resolve_config(argparse.Namespace(config=str(zero_cfg), math_dir=None, vocab_dir=None, reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(root / "zero-out"), quotas=None, cooldown_days=14, filter_current_exam=None)), date(2026, 10, 5))
        assert zero_plan["total_selected"] == 0 and all(v["status"] == "disabled" for v in zero_plan["status_by_module"].values())

        # Issue #9 regression: preview does not trigger cooldown; manifest-preview.json rejected; --plan + --filter-current-exam rejects mismatch; in-stem --- allowed
        pv_out = root / "pv-out"
        pv_cfg = root / "pv-profile.json"
        write_json(pv_cfg, {
            "enabled_subjects": ["vocab"],
            "paths": {"vocab_dir": str(vocab_dir), "weekly_output_dir": str(pv_out)},
            "weekly_review": {"cooldown_days": 14, "quotas": {"vocab": 5}},
        })
        r_pv1 = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "plan", "--config", str(pv_cfg), "--now", "2026-10-06", "--output", str(pv_out / "preview.json")], capture_output=True, text=True, encoding="utf-8")
        assert r_pv1.returncode == 0, r_pv1.stdout + r_pv1.stderr
        r_pv_bad = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "plan", "--config", str(pv_cfg), "--now", "2026-10-06", "--output", str(pv_out / "manifest-preview.json")], capture_output=True, text=True, encoding="utf-8")
        assert r_pv_bad.returncode == 1 and not (pv_out / "manifest-preview.json").exists(), r_pv_bad.stdout + r_pv_bad.stderr
        r_pv2 = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "plan", "--config", str(pv_cfg), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
        assert r_pv2.returncode == 0 and json.loads(r_pv2.stdout)["total_selected"] == 2, r_pv2.stdout

        # Reuse cross-exam plan with --filter-current-exam must fail
        cross_math_cfg = root / "cross-math.json"
        write_json(cross_math_cfg, {
            "enabled_subjects": ["math"],
            "exam_profile": {"math": "数学二"},
            "paths": {"math_dir": str(math_dir), "weekly_output_dir": str(root / "cross-out")},
            "weekly_review": {"cooldown_days": 14, "quotas": {"math_modules": {"高等数学": 5, "线性代数": 5, "概率论与数理统计": 5}}},
        })
        cross_plan_file = root / "cross-plan.json"
        r_cp = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "plan", "--config", str(cross_math_cfg), "--now", "2026-10-06", "--output", str(cross_plan_file)], capture_output=True, text=True, encoding="utf-8")
        assert r_cp.returncode == 0
        r_cb_bad = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "build", "--config", str(cross_math_cfg), "--plan", str(cross_plan_file), "--filter-current-exam"], capture_output=True, text=True, encoding="utf-8")
        assert r_cb_bad.returncode == 1 and "冲突" in r_cb_bad.stderr, r_cb_bad.stdout + r_cb_bad.stderr

        # In-stem horizontal rule --- must validate cleanly, while deleting part 2 fails
        hr_plan = _single_plan("major:hr1", "两问主观题", "第一小问\n\n---\n\n第二小问", "答案参考")
        hr_page = render_page(hr_plan)
        assert validate_pair(hr_plan, hr_page) == [], validate_pair(hr_plan, hr_page)
        assert validate_pair(hr_plan, hr_page.replace("第二小问", "", 1)), "dropping second subquestion after --- must fail"

        # Issue #8-FU1 & #8-FU2: build --plan rejects disabled subjects/modules; foreign schema rejected
        scope_out = root / "scope-plan-out"
        mv_cfg = root / "mv-cfg.json"
        write_json(mv_cfg, {
            "enabled_subjects": ["math", "vocab"],
            "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)},
            "weekly_review": {"cooldown_days": 14, "quotas": {"math_modules": {"高等数学": 2}, "vocab": 3}},
        })
        old_plan_p = root / "old-mv-plan.json"
        assert subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "plan", "--config", str(mv_cfg), "--now", "2026-10-06", "--output", str(old_plan_p)], capture_output=True, text=True, encoding="utf-8").returncode == 0
        # Foreign schema rejected as --config
        r_fcfg = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "plan", "--config", str(old_plan_p), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
        assert r_fcfg.returncode != 0 and "kaoyan-weekly-review-v3" in r_fcfg.stderr, r_fcfg.stdout + r_fcfg.stderr
        # Narrowing enabled_subjects to ["vocab"] / [] / enabled_modules=[] blocks old plan
        for narrowed in (
            {"enabled_subjects": ["vocab"], "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)}},
            {"enabled_subjects": [], "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)}},
            {"enabled_subjects": ["math", "vocab"], "weekly_review": {"enabled_modules": []}, "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)}},
        ):
            n_cfg_p = root / "narrow-cfg.json"
            write_json(n_cfg_p, narrowed)
            rn = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "build", "--config", str(n_cfg_p), "--plan", str(old_plan_p), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
            assert rn.returncode == 1 and "已禁用" in rn.stderr, rn.stdout + rn.stderr
        assert not scope_out.exists()
        # Same scope succeeds
        rok = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "build", "--config", str(mv_cfg), "--plan", str(old_plan_p), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
        assert rok.returncode == 0, rok.stdout + rok.stderr

        # Issue #9-FU: invalid manifests (mismatch, null, non-list, dup, missing page) skipped from cooldown without blocking valid ones
        cd9_dir = root / "cd9-out"
        cd9_dir.mkdir()
        valid_p = _single_plan("vocab:keep", "keep", "`keep`")
        valid_p["artifact_kind"] = "build"
        write_json(cd9_dir / "manifest-2026-10-05-ok.json", valid_p)
        (cd9_dir / "weekly-review-2026-10-05-ok.md").write_text(render_page(valid_p), encoding="utf-8", newline="\n")
        for bad_name, bad_patch in (
            ("manifest-2026-10-06-mismatch.json", {"total_selected": 1, "selected_ids": ["vocab:other"]}),
            ("manifest-2026-10-06-null.json", {"selected_ids": None}),
            ("manifest-2026-10-06-str.json", {"selected_ids": "vocab:other"}),
            ("manifest-2026-10-06-dup.json", {"selected_ids": ["vocab:a", "vocab:a"]}),
        ):
            bp_obj = _single_plan("vocab:a", "a", "`a`")
            bp_obj.update(bad_patch)
            bp_obj["artifact_kind"] = "build"
            write_json(cd9_dir / bad_name, bp_obj)
            suf = bad_name.removeprefix("manifest-").removesuffix(".json")
            (cd9_dir / f"weekly-review-{suf}.md").write_text(render_page(_single_plan("vocab:a", "a", "`a`")), encoding="utf-8", newline="\n")
        # Orphan manifest with no paired .md or broken .md without ANSWER_DIVIDER is ignored
        orphan_p = _single_plan("vocab:orphan", "orphan", "`orphan`")
        orphan_p["artifact_kind"] = "build"
        write_json(cd9_dir / "manifest-2026-10-06-orphan.json", orphan_p)
        broken_md_p = _single_plan("vocab:brokenmd", "brokenmd", "`brokenmd`")
        broken_md_p["artifact_kind"] = "build"
        write_json(cd9_dir / "manifest-2026-10-06-brokenmd.json", broken_md_p)
        (cd9_dir / "weekly-review-2026-10-06-brokenmd.md").write_text("# 残缺文件\n无答案分隔线\n", encoding="utf-8", newline="\n")
        cd9_ids = load_cooldown_ids(cd9_dir, date(2026, 10, 6), 14)
        assert cd9_ids == {"vocab:keep"}, cd9_ids

        # Security/P0: path traversal & invalid generated_date rejected on build --plan and write_build_pair
        trav_out = root / "trav-out" / "sub"
        for bad_date in ("x/../../ESCAPED", "not-a-date", "2026-02-30", "2026-10-06EXTRA"):
            tp = _single_plan("vocab:t", "t", "`t`")
            tp["generated_date"] = bad_date
            tp_file = root / "trav-plan.json"
            write_json(tp_file, tp)
            rt = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "build", "--plan", str(tp_file), "--output-dir", str(trav_out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            assert rt.returncode != 0, f"expected rejection for generated_date={bad_date!r}"
            try:
                write_build_pair(trav_out, bad_date, render_page(tp), tp)
                raise AssertionError(f"write_build_pair accepted {bad_date!r}")
            except ValueError:
                pass
        assert not (root / "ESCAPED.md").exists() and not trav_out.exists()

        # Anti-spoiler expansion: 10+ newly caught Chinese answer/solution/proof formats rejected; legitimate terms pass
        for legit_title, legit_prompt in (
            ("求函数的解析式", "已知 $f(x+1)=x^2$，求函数的解析式。"),
            ("空间解析几何", "求空间解析几何中两直线的夹角。"),
            ("2024数二解答题第17题", "这是一道解答题，求极限。"),
            ("解析函数性质", "已知解析函数 $f(z)$ 满足柯西-黎曼方程。"),
            ("不等式证明题", "证明以下不等式：对任意 $x>0$，有 $e^x > 1+x$。"),
        ):
            ok_plan = _single_plan("m:legit", legit_title, legit_prompt)
            assert validate_pair(ok_plan, render_page(ok_plan)) == [], f"false positive on {legit_title}: {legit_prompt}"
        for leaked_snippet in (
            "【答案】B",
            "【参考答案】AC",
            "【解析】由洛必达法则可得结果。",
            "【试题解析】本题考查中值定理。",
            "【解答】令 $t=x+1$ 得结果。",
            "【思路】先求一阶导再分讨论区间。",
            "【分析】本题关键是找到不动点。",
            "【点评】易错点在于忽略定义域。",
            "（答案：B）",
            "1. 答案：C",
            "答案为 D",
            "综上所述，故选 B。",
            "因此本题应选 AC",
            "故答案选 A",
            "证明：设 $F(x)=e^x-1-x$。",
            "### 答案解析\n逐步推导。",
            "## 解答过程\n第一步求导。",
            "### 思路分析\n换元。",
            "#### 证明过程\n由拉格朗日中值定理。",
            "### 详解\n详细步骤。",
        ):
            leak_plan = _single_plan("m:leak2", "防剧透测试", f"请完成本题。\n{leaked_snippet}")
            assert validate_pair(leak_plan, render_page(leak_plan)), f"missed spoiler: {leaked_snippet!r}"

        # Cooldown decoupled from student annotations on weekly-review-*.md
        annot_dir = root / "annot-out"
        annot_plan = _single_plan("vocab:annotated", "annotated", "`annotated`")
        annot_plan["generated_date"] = "2026-10-05"
        annot_md, annot_js = write_build_pair(annot_dir, "2026-10-05", render_page(annot_plan), annot_plan)
        annot_orig = annot_md.read_text(encoding="utf-8")
        annot_edited = annot_orig.replace(
            "`annotated`",
            "`annotated`\n\n我的答案：有注释的\n解：复盘笔记，记住了。",
            1,
        )
        annot_md.write_text(annot_edited, encoding="utf-8", newline="\n")
        assert load_cooldown_ids(annot_dir, date(2026, 10, 8), 14) == {"vocab:annotated"}
        # Explicit validate_pair stays strict on annotated pages
        assert validate_pair(json.loads(annot_js.read_text(encoding="utf-8")), annot_edited)

        # In-prompt ### 1. / ### 2. subheadings build & validate cleanly across items and sections
        subh_plan = {
            "schema": "kaoyan-weekly-review-v3",
            "generated_date": "2026-10-06",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"major": "专业课主观题 / 背诵抽查", "vocab": "英语难词（英译汉辨认）"},
            "sections": {
                "major": [
                    {"uid": "major:tree", "subject": "major", "title": "二叉树遍历", "prompt": "### 1. 写出前序遍历\n### 2. 写出中序遍历", "answer_note": "参考遍历顺序"},
                    {"uid": "major:graph", "subject": "major", "title": "图的遍历", "prompt": "简述 BFS 队列实现。", "answer_note": "参考 BFS"},
                ],
                "vocab": [
                    {"uid": "vocab:sub", "subject": "vocab", "title": "subordinate", "prompt": "`subordinate`（adj.）", "answer_note": "从属的"},
                ],
            },
            "selected_ids": ["major:tree", "major:graph", "vocab:sub"],
            "total_selected": 3,
        }
        subh_page = render_page(subh_plan)
        assert validate_pair(subh_plan, subh_page) == [], validate_pair(subh_plan, subh_page)
        assert validate_pair(subh_plan, subh_page.replace("### 2. 写出中序遍历", "", 1))

        # Politics & major single-item OCR spoiler warns and skips without killing multi-subject build
        pol_spoil_dir = root / "pol-spoil"
        pol_spoil_dir.mkdir()
        (pol_spoil_dir / "questions.csv").write_text(
            "question_id,source_version,source,subject,source_chapter,qtype,question_no,mapped_unit,confirmed_concept,root_cause,performance,my_answer,correct_answer,lesson,first_seen,last_seen,attempt_count,wrong_count,redo_status,last_redo_date,evidence_paths,source_kind,paper_no,question_text,analysis,event_context\n"
            "p-bad,2027,卷A,马原,,单选,1,第一章,概念,错因,错,A,B,教训,2026-10-01,2026-10-01,1,1,未重做,,a.jpg,模拟题,第1套,下列正确的是？【答案】B,,\n"
            "p-ok,2027,卷A,马原,,单选,2,第一章,概念,错因,错,A,C,教训,2026-10-01,2026-10-01,1,1,未重做,,b.jpg,模拟题,第1套,下列关于实践的说法正确的是？,,\n",
            encoding="utf-8",
        )
        maj_spoil_path = root / "maj-spoil.json"
        write_json(maj_spoil_path, {
            "schema": 1,
            "questions": {
                "M-BAD": {"title": "混入答案题", "chapter": "第1章", "kind": "简答", "question": "简述原理。\n【参考答案】这里是泄露答案。", "answer": "原答案", "state": "待复习", "changed_on": "2026-10-01"},
                "M-OK": {"title": "干净题", "chapter": "第1章", "kind": "简答", "question": "简述扩散机制。", "answer": "空位与间隙机制。", "state": "待复习", "changed_on": "2026-10-01"},
            },
            "events": [],
        })
        grace_out = root / "grace-out"
        grace_cfg = root / "grace-profile.json"
        write_json(grace_cfg, {
            "enabled_subjects": ["vocab", "politics", "major"],
            "paths": {"vocab_dir": str(vocab_dir), "politics_dir": str(pol_spoil_dir), "major_store": str(maj_spoil_path), "weekly_output_dir": str(grace_out)},
            "weekly_review": {"cooldown_days": 14, "quotas": {"vocab": 5, "politics": 5, "major": 5}},
        })
        r_grace = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "build", "--config", str(grace_cfg), "--now", "2026-10-06"],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r_grace.returncode == 0 and "[WARN]" in r_grace.stderr, r_grace.stdout + r_grace.stderr
        grace_man = json.loads((grace_out / "manifest-2026-10-06.json").read_text(encoding="utf-8"))
        assert "politics:p-bad" not in grace_man["selected_ids"] and "politics:p-ok" in grace_man["selected_ids"]
        assert "major:M-BAD" not in grace_man["selected_ids"] and "major:M-OK" in grace_man["selected_ids"]
        assert "vocab:obscure" in grace_man["selected_ids"]

        # Cooldown exact 14-day boundary: 2026-10-01 blocked through Day +13 (2026-10-14), released on Day +14 (2026-10-15)
        cd_bound_dir = root / "cd-bound-out"
        bp_cd = _single_plan("vocab:day14", "day14", "`day14`")
        bp_cd["generated_date"] = "2026-10-01"
        write_build_pair(cd_bound_dir, "2026-10-01", render_page(bp_cd), bp_cd)
        assert load_cooldown_ids(cd_bound_dir, date(2026, 10, 14), 14) == {"vocab:day14"}
        assert load_cooldown_ids(cd_bound_dir, date(2026, 10, 15), 14) == set()

        # Math exam alias normalization (数二 -> 数学二) preserves cooldown across rename
        alias_math = root / "alias-math"
        alias_math.mkdir()
        alias_out = root / "alias-out"
        write_json(alias_math / "记录快照.json", {
            "tables": [{"name": "数学错题复盘记录", "rows": [
                {"题目": "别名题", "题号": "1", "题目标识": "2025|第1题", "卷种": "数二", "模块": "高等数学", "掌握等级": "C｜被动理解", "date:最近复盘:start": "2026-10-01"},
            ]}]
        })
        alias_cfg = resolve_config(argparse.Namespace(config=None, math_dir=str(alias_math), vocab_dir=None, reading_dir=None, writing_dir=None, politics_dir=None, major_store=None, output_dir=str(alias_out), quotas=None, cooldown_days=14, filter_current_exam=None))
        p_al1 = make_plan(alias_cfg, date(2026, 10, 1))
        assert p_al1["selected_ids"] == ["math:数学二|2025|第1题"], p_al1["selected_ids"]
        write_build_pair(alias_out, "2026-10-01", render_page(p_al1), p_al1)
        # Rename 数二 -> 数学二 in store; Day +5 must remain in cooldown
        write_json(alias_math / "记录快照.json", {
            "tables": [{"name": "数学错题复盘记录", "rows": [
                {"题目": "别名题", "题号": "1", "题目标识": "2025|第1题", "卷种": "数学二", "模块": "高等数学", "掌握等级": "C｜被动理解", "date:最近复盘:start": "2026-10-01"},
            ]}]
        })
        p_al2 = make_plan(alias_cfg, date(2026, 10, 6))
        assert p_al2["total_selected"] == 0 and p_al2["skipped_in_cooldown"] == 1, p_al2

        # Truthy non-dict profile.json rejected cleanly without AttributeError traceback; out-of-range tz safe
        bad_prof = root / "bad-nondict-profile.json"
        write_json(bad_prof, {"schema": "kaoyan-skills-profile-v1", "paths": ["bad"]})
        r_bprof = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "inspect-local", "--config", str(bad_prof)],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r_bprof.returncode != 0 and "Traceback" not in r_bprof.stderr and "AttributeError" not in r_bprof.stderr, r_bprof.stderr
        assert _resolve_tz("+99") is None and _resolve_tz("Etc/GMT+12") is not None

    print("PASS: kaoyan-weekly-review self-test (allowlist stem, expanded anti-spoiler, path-traversal guard, anchor-bounded subheadings, annotated cooldown, 14-day boundary, math exam alias, graceful spoiler skip, non-dict profile guard)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Pure-local pluggable-subject Kaoyan weekly review generator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", help="profile.json 路径（缺省自动读取活动配置指针）")
        p.add_argument("--math-dir")
        p.add_argument("--vocab-dir")
        p.add_argument("--reading-dir")
        p.add_argument("--writing-dir")
        p.add_argument("--politics-dir")
        p.add_argument("--major-store")
        p.add_argument("--output-dir")
        p.add_argument("--quotas", help="JSON 字符串覆盖各模块抽题数量")
        p.add_argument("--cooldown-days", type=int)
        p.add_argument("--filter-current-exam", action="store_true", default=None, help="仅抽取与 profile.json 当前卷种一致的数学/阅读题目")
        p.add_argument("--now", help="基准日期 YYYY-MM-DD")

    p_ins = sub.add_parser("inspect-local", help="只读检查各科本地数据可用性与数量")
    add_common(p_ins)
    p_ins.add_argument("--format", choices=["json", "text"], default="text")

    p_plan = sub.add_parser("plan", help="生成本周抽题计划（不写练习页）")
    add_common(p_plan)
    p_plan.add_argument("--format", choices=["json", "text"], default="json")
    p_plan.add_argument("--output")

    p_build = sub.add_parser("build", help="生成 Markdown 周练页与 manifest JSON")
    add_common(p_build)
    p_build.add_argument("--plan", help="复用已生成的计划 JSON")

    p_val = sub.add_parser("validate", help="校验生成的练习页与 manifest 是否一致且未泄露答案")
    p_val.add_argument("--manifest", required=True)
    p_val.add_argument("--page", required=True)

    sub.add_parser("self-test", help="在隔离临时目录运行端到端自测")
    return ap


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args()
    if args.cmd == "self-test":
        return run_self_test()
    if args.cmd == "validate":
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig"))
        page_text = Path(args.page).read_text(encoding="utf-8-sig")
        errs = validate_pair(manifest, page_text)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print("VALID: manifest counts match and question section has no leaked answers/diagnoses.")
        return 0

    cfg = resolve_config(args)
    ref_date = today_in_tz(args.now, cfg["timezone"])
    if args.cmd == "inspect-local":
        inv = collect_inventory(cfg, ref_date)
        summary: dict[str, Any] = {k: {"status": v["status"], "count": v["count"]} for k, v in inv.items()}
        if cfg["writing_enabled"] or cfg["stores"]["writing"]:
            summary["writing"] = load_writing_info(cfg["stores"]["writing"])
        if args.format == "json":
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            for k, info in summary.items():
                extra = f"（仅状态展示）" if k == "writing" else ""
                print(f"{k:10s} | {info['status']:11s} | {info['count']} 项候选{extra}")
        return 0
    if args.cmd == "plan":
        plan = make_plan(cfg, ref_date)
        text = json.dumps(plan, ensure_ascii=False, indent=2) if args.format == "json" else "\n".join(
            f"{bucket}: {len(plan['sections'].get(bucket, []))} 项" for bucket, _ in _ordered_buckets(plan)
        )
        if args.output:
            out_p = Path(args.output).expanduser().resolve()
            out_root = cfg["output_dir"].resolve()
            if out_p.name.startswith("manifest-") and out_p.name.endswith(".json") and (out_p.parent == out_root or out_p.is_relative_to(out_root)):
                print(
                    f"ERROR: 预览计划禁止使用保留文件名 {out_p.name} 保存在周练输出目录中，以免误触发冷却；"
                    "请改名（例如 preview.json）或保存到其他目录。",
                    file=sys.stderr,
                )
                return 1
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(text + "\n", encoding="utf-8", newline="")
        print(text)
        return 0
    if args.cmd == "build":
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig")) if args.plan else make_plan(cfg, ref_date)
        if not isinstance(plan, dict):
            print("ERROR: 计划文件顶层必须是 JSON 对象。", file=sys.stderr)
            return 1
        try:
            day_str = _validate_generated_date(plan.get("generated_date"))
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        if args.plan:
            disabled_conflicts: list[str] = []
            for bkey, b_items in (plan.get("sections") or {}).items():
                if not b_items:
                    continue
                mod_name = _bucket_to_module(str(bkey))
                if mod_name not in cfg["enabled"]:
                    disabled_conflicts.append(f"{bkey}（{len(b_items)} 项，对应模块 {mod_name}）")
            if disabled_conflicts:
                print(
                    "ERROR: 计划文件包含当前配置已禁用的科目或模块："
                    + "、".join(disabled_conflicts)
                    + "；请重新执行 plan 预览后再出卷。",
                    file=sys.stderr,
                )
                return 1
        if args.plan and cfg.get("filter_current_exam"):
            ep = cfg.get("exam_profile") or {}
            conflicts: list[str] = []
            for b_items in (plan.get("sections") or {}).values():
                for it in b_items or []:
                    subj_k = clean(it.get("subject"))
                    if subj_k.startswith("math:") and ep.get("math"):
                        it_ex = MATH_EXAM_ALIASES.get(clean(it.get("exam")), clean(it.get("exam")))
                        if it_ex and it_ex != ep["math"]:
                            conflicts.append(f"{clean(it.get('uid'))}（{it_ex} != {ep['math']}）")
                    elif subj_k == "reading_passages" and ep.get("english"):
                        it_ex = EN_EXAM_ALIASES.get(clean(it.get("exam")), clean(it.get("exam")))
                        if it_ex and it_ex != ep["english"]:
                            conflicts.append(f"{clean(it.get('uid'))}（{it_ex} != {ep['english']}）")
            if conflicts:
                print(
                    "ERROR: 计划文件包含与当前卷种过滤条件冲突的条目："
                    + "、".join(conflicts)
                    + "；请重新执行 plan --filter-current-exam 生成新计划。",
                    file=sys.stderr,
                )
                return 1
        page_text = render_page(plan)
        errs = validate_pair(plan, page_text)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        out_dir = cfg["output_dir"]
        try:
            page_path, manifest_path = write_build_pair(out_dir, day_str, page_text, plan, cfg["timezone"])
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"BUILT: total={plan['total_selected']} page={page_path} manifest={manifest_path}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
