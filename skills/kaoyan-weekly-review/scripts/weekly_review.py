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
        raw = now_arg.strip()
        if not ISO_DATE_RE.fullmatch(raw):
            raise SystemExit(f"错误：--now 日期格式无效：{now_arg!r}（需为严格 YYYY-MM-DD）")
        try:
            return date.fromisoformat(raw)
        except ValueError as exc:
            raise SystemExit(f"错误：--now 不是有效日历日期：{now_arg!r}") from exc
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
        try:
            snap = json.loads(snap_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARN] 数学 记录快照.json 读取或解析失败：{exc}", file=sys.stderr)
            return "unavailable", []
        if not isinstance(snap, dict):
            print("[WARN] 数学 记录快照.json 根对象必须是 JSON 字典", file=sys.stderr)
            return "unavailable", []
        tables = snap.get("tables", [])
        if not isinstance(tables, list):
            print("[WARN] 数学 记录快照.json tables 字段必须是列表", file=sys.stderr)
            return "unavailable", []
        for table in tables:
            if not isinstance(table, dict):
                continue
            for r in table.get("rows", []) if isinstance(table.get("rows"), list) else []:
                if not isinstance(r, dict):
                    continue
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
    seen_math: set[tuple[str, str]] = set()
    for r in rows:
        ident = clean(r.get("题目标识")).replace("\\|", "|") or clean(r.get("url"))
        if not ident:
            continue
        module = normalize_math_module(clean(r.get("模块")))
        raw_exam = clean(r.get("卷种"))
        exam = MATH_EXAM_ALIASES.get(raw_exam, raw_exam) if raw_exam else "数学"
        dedup_key = (exam, ident)
        if dedup_key in seen_math:
            print(f"[WARN] 跳过重复数学记录：{exam}|{ident}", file=sys.stderr)
            continue
        seen_math.add(dedup_key)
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
        wrong_raw = clean(r.get("wrong_count"))
        if not wrong_raw:
            wrong_cnt = 0
        elif wrong_raw.isdigit():
            wrong_cnt = int(wrong_raw)
        else:
            print(f"[WARN] 政治题 {qid} wrong_count 非法（{wrong_raw!r}），按 0 处理", file=sys.stderr)
            wrong_cnt = 0
        source_kind = clean(r.get("source_kind")) or ("肖1000" if clean(r.get("source")) == "肖1000" else "")
        is_mock = source_kind == "模拟题"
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
    try:
        data = json.loads(store_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[WARN] 专业课台账读取或解析失败：{exc}", file=sys.stderr)
        return "unavailable", []
    if not isinstance(data, dict):
        print("[WARN] 专业课台账根对象必须是 JSON 字典", file=sys.stderr)
        return "unavailable", []
    questions = data.get("questions", {})
    if not isinstance(questions, dict):
        print("[WARN] 专业课台账 questions 字段必须是字典", file=sys.stderr)
        return "unavailable", []
    if not questions:
        return "empty", []
    raw_events = data.get("events", [])
    if not isinstance(raw_events, list):
        print("[WARN] 专业课台账 events 字段必须是列表，按空列表处理", file=sys.stderr)
        raw_events = []
    valid_events = [e for e in raw_events if isinstance(e, dict)]
    replaced = {e.get("supersedes") for e in valid_events if e.get("supersedes")}
    ev_by_q: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in valid_events:
        if e.get("id") not in replaced and e.get("qid") is not None:
            ev_by_q[str(e["qid"])].append(e)
    items: list[dict[str, Any]] = []
    for qid, q in questions.items():
        if not isinstance(q, dict):
            continue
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
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    import test_weekly_review

    return test_weekly_review.main()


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
