"""Seven strictly read-only adapters for kaoyan-skills local stores.

Guarantees:
- Never creates directories, CSVs, plans, or lock files.
- Never opens directories belonging to disabled subjects.
- Tracks exact content digests for every read file to power --if-stale.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .config import clean

MATH_TABLES = ("数学错题复盘记录", "数学真题错题复盘记录", "数学模拟卷错题复盘记录")
MAJOR_RATINGS = {"熟练": 0, "模糊": 1, "有问题": 2, "忘记": 3}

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


class SourceTracker:
    """Collects deterministic content fingerprints for all inspected source files."""

    def __init__(self) -> None:
        self.entries: list[tuple[str, str]] = []

    def record_bytes(self, logical_key: str, raw: bytes) -> None:
        self.entries.append((logical_key, hashlib.sha256(raw).hexdigest()))

    def record_missing(self, logical_key: str) -> None:
        self.entries.append((logical_key, "__MISSING__"))

    def record_state(self, logical_key: str, state: str) -> None:
        self.entries.append((logical_key, hashlib.sha256(state.encode("utf-8")).hexdigest()))

    def read_text(self, path: Path, logical_key: str) -> str:
        raw = path.read_bytes()
        self.record_bytes(logical_key, raw)
        return raw.decode("utf-8-sig")

    def read_csv_rows(self, path: Path, logical_key: str) -> tuple[list[str], list[dict[str, str]]]:
        txt = self.read_text(path, logical_key)
        lines = txt.splitlines()
        if not lines:
            return [], []
        reader = csv.DictReader(lines)
        fieldnames = list(reader.fieldnames or [])
        rows = [{k: clean(v) for k, v in r.items() if k is not None} for r in reader]
        return fieldnames, rows

    def digest_map(self) -> list[list[str]]:
        return [[k, h] for k, h in sorted(self.entries)]


def _has_spoiler(text: str) -> bool:
    return has_spoiler(text)


def _canon_ident(ident: str) -> str:
    return canon_ident(ident)


def _resolve_math_body(folder: Path, ident: str, all_idents: set[str]) -> tuple[Path | None, bool]:
    path = resolve_existing_body_path(folder, ident, all_idents)
    if path is not None:
        return path, False
    old_name = legacy_body_name(ident)
    if (folder / old_name).is_file():
        colliders = {canon_ident(x) for x in all_idents if legacy_body_name(x) == old_name}
        if len(colliders) > 1:
            return None, True
    return None, False


def _extract_strict_stem(md_text: str) -> str:
    in_stem = False
    lines: list[str] = []
    for line in md_text.splitlines():
        if not in_stem:
            if STRICT_STEM_HEADING_RE.match(line.strip()):
                in_stem = True
            continue
        if re.match(r"^\s*#{1,6}\s", line) or has_spoiler(line):
            break
        lines.append(line)
    candidate = "\n".join(lines).strip()
    return "" if (not candidate or has_spoiler(candidate)) else candidate


def _norm_math_module(raw: str) -> str:
    return _canon_math_module(clean(raw))


def _parse_date(raw: str) -> date | None:
    s = clean(raw)[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _norm_word(word: str) -> str:
    return " ".join(clean(word).split()).lower()


def _infer_vocab_phase(quiz_type: str) -> str:
    value = (quiz_type or "").lower()
    return "repair" if any(token in value for token in ("回炉", "复习", "重测", "二次", "retest", "repair")) else "first"


def _parse_score_safe(raw: str) -> tuple[float | None, str, bool]:
    """Return (numeric_value, display_str, is_valid_or_empty)."""
    txt = clean(raw)
    if not txt:
        return None, "", True
    if "/" in txt:
        parts = txt.split("/")
        if len(parts) != 2:
            return None, txt, False
        try:
            num, den = float(parts[0].strip()), float(parts[1].strip())
        except ValueError:
            return None, txt, False
        if not (math.isfinite(num) and math.isfinite(den)) or den <= 0 or den > 30 or num < 0 or num > den:
            return None, txt, False
        return num, f"{num:g}", True
    try:
        val = float(txt)
    except ValueError:
        return None, txt, False
    if not math.isfinite(val) or val < 0 or val > 30:
        return None, txt, False
    return val, f"{val:g}", True


def _empty_result(subject: str, status: str, warnings: list[str] | None = None) -> dict[str, Any]:
    return {
        "subject": subject,
        "status": status,
        "items": [],
        "events": [],
        "warnings": warnings or [],
        "meta": {},
    }


def load_math(store_dir: Path | None, tracker: SourceTracker, as_of: date) -> dict[str, Any]:
    if store_dir is None or not store_dir.is_dir():
        tracker.record_missing("math:dir")
        return _empty_result("math", "unavailable")

    warnings: list[str] = []
    lock_exists = (store_dir / ".store.lock").exists()
    tracker.record_state("math:.store.lock", "present" if lock_exists else "absent")
    if lock_exists:
        warnings.append("数学错题库当前存在 .store.lock，可能有写入进行中；建议稍后重新构建。")
    pending_path = store_dir / ".manifest-pending.json"
    if pending_path.is_file():
        tracker.record_bytes("math:.manifest-pending.json", pending_path.read_bytes())
        warnings.append("数学错题库存在未完成事务 .manifest-pending.json，建议先用原 manifest 重试恢复。")
    else:
        tracker.record_state("math:.manifest-pending.json", "absent")

    rows_raw: list[tuple[str, dict[str, Any]]] = []
    snap_path = store_dir / "记录快照.json"
    source_mode = "none"
    if snap_path.is_file():
        source_mode = "snapshot"
        try:
            snap = json.loads(tracker.read_text(snap_path, "math:记录快照.json"))
        except (OSError, json.JSONDecodeError) as exc:
            warnings.append(f"数学 记录快照.json 解析失败：{exc}")
            return _empty_result("math", "unavailable", warnings)
        if not isinstance(snap, dict):
            warnings.append("数学 记录快照.json 根对象必须是 JSON 字典。")
            return _empty_result("math", "unavailable", warnings)
        tables_raw = snap.get("tables")
        if tables_raw is not None and not isinstance(tables_raw, list):
            warnings.append("数学 记录快照.json 的 tables 字段必须是列表。")
            return _empty_result("math", "unavailable", warnings)
        for t in (tables_raw or []):
            if not isinstance(t, dict):
                continue
            tname = clean(t.get("name")) or "数学错题复盘记录"
            t_rows = t.get("rows")
            if not isinstance(t_rows, list):
                continue
            for r in t_rows:
                if isinstance(r, dict):
                    rows_raw.append((tname, r))
    else:
        found_csv = False
        for tname in MATH_TABLES:
            cp = store_dir / f"{tname}.csv"
            if cp.is_file():
                found_csv = True
                try:
                    _, c_rows = tracker.read_csv_rows(cp, f"math:{tname}.csv")
                    for r in c_rows:
                        rows_raw.append((tname, r))
                except (OSError, UnicodeDecodeError) as exc:
                    warnings.append(f"数学 {tname}.csv 读取失败：{exc}")
        if found_csv:
            source_mode = "csv"

    # Read whole-paper estimates independently.
    scores: list[dict[str, Any]] = []
    score_path = store_dir / "真题估分.csv"
    if score_path.is_file():
        try:
            _, s_rows = tracker.read_csv_rows(score_path, "math:真题估分.csv")
            for r in s_rows:
                try:
                    lo = float(r["估分下限"])
                    hi = float(r["估分上限"])
                except (KeyError, ValueError):
                    warnings.append(f"数学真题估分存在无法解析的分数行：{r.get('年份', '?')}")
                    continue
                if not (math.isfinite(lo) and math.isfinite(hi)) or lo < 0 or hi > 150 or lo > hi:
                    warnings.append(
                        f"数学真题估分存在非法或越界数值行：{r.get('年份', '?')} ({r.get('估分下限', '')}–{r.get('估分上限', '')})"
                    )
                    continue
                scores.append(
                    {
                        "year": clean(r.get("年份")),
                        "exam": MATH_EXAM_ALIASES.get(clean(r.get("卷种")), clean(r.get("卷种"))) or "数学",
                        "low": lo,
                        "high": hi,
                        "mid": round((lo + hi) / 2.0, 1),
                        "kind": clean(r.get("口径")) or "估分",
                        "date": clean(r.get("批改日期")),
                        "basis": clean(r.get("依据")),
                    }
                )
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"数学 真题估分.csv 读取失败：{exc}")
    else:
        tracker.record_missing("math:真题估分.csv")

    # Load optional reports list for resources view.
    reports: list[dict[str, str]] = []
    rep_dir = store_dir / "正文" / "报告"
    if rep_dir.is_dir():
        for rp in sorted(rep_dir.glob("*.md")):
            try:
                body = tracker.read_text(rp, f"math:report/{rp.name}")
            except (OSError, UnicodeDecodeError):
                continue
            reports.append({"label": rp.stem, "rel_path": f"正文/报告/{rp.name}", "body": body})

    if source_mode == "none":
        tracker.record_missing("math:tables")
        return _empty_result("math", "unavailable", warnings)
    if not rows_raw:
        return {"subject": "math", "status": "empty", "items": [], "events": [], "warnings": warnings, "meta": {"source_mode": source_mode, "scores": scores, "reports": reports}}

    all_idents = {_canon_ident(clean(r.get("题目标识")) or clean(r.get("url"))) for _, r in rows_raw}
    all_idents.discard("")

    seen_keys: set[tuple[str, str]] = set()
    dup_count = 0
    items: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    body_dir = store_dir / "正文" / "错题"
    stem_dir = store_dir / "正文" / "题干"

    for idx, (tname, r) in enumerate(rows_raw):
        ident = _canon_ident(clean(r.get("题目标识")) or clean(r.get("url")))
        if not ident:
            warnings.append(f"数学 {tname} 第 {idx + 1} 行缺少题目标识，已跳过。")
            continue
        exam = MATH_EXAM_ALIASES.get(clean(r.get("卷种")), clean(r.get("卷种"))) or "数学"
        dedup_key = (exam, ident)
        if dedup_key in seen_keys:
            dup_count += 1
            continue
        seen_keys.add(dedup_key)

        module = _norm_math_module(clean(r.get("模块")))
        mastery = clean(r.get("掌握等级"))
        recur = clean(r.get("重复状态"))
        first_date = clean(r.get("date:首次复盘:start") or r.get("首次复盘"))[:10]
        last_date = clean(r.get("date:最近复盘:start") or r.get("最近复盘"))[:10]
        rev_raw = clean(r.get("复盘次数"))
        try:
            rev_count = int(rev_raw) if rev_raw else 0
        except ValueError:
            rev_count = 0

        raw_causes = r.get("深层错因")
        if isinstance(raw_causes, list):
            deep_causes = [clean(x) for x in raw_causes if clean(x)]
        else:
            deep_causes = [x.strip() for x in re.split(r"[；;]", clean(raw_causes)) if x.strip()]

        bpath, b_collided = _resolve_math_body(body_dir, ident, all_idents)
        spath, s_collided = _resolve_math_body(stem_dir, ident, all_idents)
        if b_collided or s_collided:
            warnings.append(f"数学命名碰撞：{ident}（共享旧文件名，已跳过关联正文防串题）")

        body_md = ""
        if bpath is not None:
            try:
                body_md = tracker.read_text(bpath, f"math:body/{bpath.name}")
            except (OSError, UnicodeDecodeError):
                warnings.append(f"数学正文读取失败：{bpath.name}")
        stem_md = ""
        if spath is not None:
            try:
                raw_stem = tracker.read_text(spath, f"math:stem/{spath.name}").strip()
                if raw_stem and not has_spoiler(raw_stem):
                    stem_md = raw_stem
                elif raw_stem:
                    warnings.append(f"数学题干检测到答案或诊断标记，已跳过预览：{spath.name}")
            except (OSError, UnicodeDecodeError):
                warnings.append(f"数学题干读取失败：{spath.name}")
        if not stem_md:
            row_stem = clean(r.get("题干"))
            if row_stem and not _has_spoiler(row_stem):
                stem_md = row_stem
            elif body_md:
                stem_md = _extract_strict_stem(body_md)

        title = clean(r.get("题目")) or clean(r.get("题号")) or ident
        qno = clean(r.get("题号"))
        chapter = clean(r.get("章节")) or module
        err_type = clean(r.get("错误类型"))
        diag = clean(r.get("核心诊断"))
        fp = clean(r.get("错因机制指纹"))
        is_hv = str(r.get("高价值题") or "").strip().lower() in {"true", "1", "yes"}
        needs_review = mastery.startswith(("C", "D")) or recur == "仍在重复"

        uid = f"math-{len(items)}"
        handoff = f"只复核 {exam}「{title}」（{module} · {chapter}）。先基于原题给证据和判断，暂不保存。"
        flags: list[str] = []
        if b_collided or s_collided:
            flags.append("命名碰撞")
        if not stem_md:
            flags.append("缺独立题干")
        if not body_md:
            flags.append("缺复盘正文")
        if not recur:
            flags.append("重复状态待判定")

        items.append(
            {
                "id": uid,
                "subject": "math",
                "title": title,
                "table": tname,
                "exam": exam,
                "module": module,
                "chapter": chapter,
                "qno": qno,
                "status": mastery or "未评级",
                "recurrence": recur or "待判定",
                "error_type": err_type,
                "deep_causes": deep_causes,
                "diagnosis": diag,
                "fingerprint": fp,
                "high_value": is_hv,
                "review_count": rev_count,
                "first_date": first_date,
                "date": last_date or first_date,
                "needs_review": needs_review,
                "stem_md": stem_md,
                "body_md": body_md,
                "source_label": f"{tname} / {bpath.name if bpath else body_name(ident)}",
                "flags": flags,
                "handoff": handoff,
            }
        )
        # Snapshot date distribution only (explicitly not reconstructed full attempt history).
        for d_val in {first_date, last_date}:
            pd = _parse_date(d_val)
            if pd and pd <= as_of:
                events.append({"date": pd.isoformat(), "subject": "math", "kind": "snapshot_date"})

    if dup_count:
        warnings.append(f"数学库发现 {dup_count} 条重复 (卷种, 题目标识) 记录，统计已去重。")

    return {
        "subject": "math",
        "status": "ok",
        "items": items,
        "events": events,
        "warnings": warnings,
        "meta": {"source_mode": source_mode, "scores": scores, "reports": reports},
    }


def load_reading(store_dir: Path | None, tracker: SourceTracker, as_of: date) -> dict[str, Any]:
    if store_dir is None or not store_dir.is_dir():
        tracker.record_missing("reading:dir")
        return _empty_result("reading", "unavailable")

    warnings: list[str] = []
    att_path = store_dir / "attempts.csv"
    err_path = store_dir / "errors.csv"
    if not att_path.is_file() and not err_path.is_file():
        tracker.record_missing("reading:csvs")
        return _empty_result("reading", "unavailable")

    attempts: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    legacy_header = False
    att_core = {"attempt_id", "year", "module", "unit", "date"}
    err_core = {"attempt_id", "year", "module", "unit", "item", "root_cause"}
    if att_path.is_file():
        try:
            att_fields, raw_attempts = tracker.read_csv_rows(att_path, "reading:attempts.csv")
            if att_fields and not att_core.issubset(set(att_fields)):
                legacy_header = True
                warnings.append("阅读 attempts.csv 表头不符合当前规范（可能是未迁移的旧版 CSV），请运行 kaoyan-reading/scripts/stats.py migrate。")
            else:
                attempts = raw_attempts
                if att_fields and "exam" not in att_fields:
                    warnings.append("阅读 attempts.csv 缺少 exam 列，建议运行 stats.py migrate 补齐卷别。")
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"阅读 attempts.csv 读取失败：{exc}")
    if err_path.is_file():
        try:
            err_fields, raw_errors = tracker.read_csv_rows(err_path, "reading:errors.csv")
            if err_fields and not err_core.issubset(set(err_fields)):
                legacy_header = True
                warnings.append("阅读 errors.csv 表头不符合当前规范（可能是未迁移的旧版 CSV），请运行 kaoyan-reading/scripts/stats.py migrate。")
            else:
                errors = raw_errors
                if err_fields and "exam" not in err_fields:
                    warnings.append("阅读 errors.csv 缺少 exam 列，建议运行 stats.py migrate 补齐卷别。")
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"阅读 errors.csv 读取失败：{exc}")
    else:
        tracker.record_missing("reading:errors.csv")
    if not att_path.is_file():
        tracker.record_missing("reading:attempts.csv")

    att_by_id = {r.get("attempt_id", ""): r for r in attempts if r.get("attempt_id")}
    link_fields = ("exam", "year", "module", "unit", "variant")
    mismatch_count = 0
    items: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    event_keys: set[tuple[str, ...]] = set()
    pending_event_keys: set[tuple[str, ...]] = set()
    attempt_scores: list[dict[str, Any]] = []

    for r in attempts:
        pd = _parse_date(r.get("date", ""))
        if pd and pd <= as_of:
            events.append({"date": pd.isoformat(), "subject": "reading", "kind": "attempt"})
        raw_sc = clean(r.get("score_actual"))
        raw_lo = clean(r.get("score_low"))
        raw_hi = clean(r.get("score_high"))
        if raw_sc:
            try:
                sc_val = float(raw_sc)
            except ValueError:
                sc_val = None
            if sc_val is None or not math.isfinite(sc_val) or sc_val < 0 or sc_val > 100:
                warnings.append(f"阅读 attempts.csv 存在非法 score_actual：{r.get('attempt_id') or r.get('year') or '?'} ({raw_sc})")
            else:
                attempt_scores.append(
                    {
                        "date": clean(r.get("date"))[:10],
                        "exam": clean(r.get("exam")) or "待确认",
                        "label": f"{clean(r.get('year'))} {clean(r.get('unit')) or clean(r.get('module'))}".strip(),
                        "module": clean(r.get("module")),
                        "variant": clean(r.get("variant")),
                        "score": sc_val,
                    }
                )
        elif raw_lo or raw_hi:
            try:
                lo_v = float(raw_lo) if raw_lo else None
                hi_v = float(raw_hi) if raw_hi else None
            except ValueError:
                warnings.append(f"阅读 attempts.csv 存在无法解析的翻译分数区间：{r.get('attempt_id') or r.get('year') or '?'}")
            else:
                vals = [v for v in (lo_v, hi_v) if v is not None]
                bad = any((not math.isfinite(v) or v < 0 or v > 100) for v in vals) or (
                    lo_v is not None and hi_v is not None and lo_v > hi_v
                )
                if bad:
                    warnings.append(
                        f"阅读 attempts.csv 存在非法翻译分数区间：{r.get('attempt_id') or r.get('year') or '?'} ({raw_lo}–{raw_hi})"
                    )
                elif vals:
                    lo_eff = lo_v if lo_v is not None else hi_v
                    hi_eff = hi_v if hi_v is not None else lo_v
                    attempt_scores.append(
                        {
                            "date": clean(r.get("date"))[:10],
                            "exam": clean(r.get("exam")) or "待确认",
                            "label": f"{clean(r.get('year'))} {clean(r.get('unit')) or clean(r.get('module'))}".strip(),
                            "module": clean(r.get("module")),
                            "variant": clean(r.get("variant")),
                            "score_low": lo_eff,
                            "score_high": hi_eff,
                            "low": lo_eff,
                            "high": hi_eff,
                        }
                    )

    for r in errors:
        exam = clean(r.get("exam")) or "待确认"
        year = clean(r.get("year"))
        module = clean(r.get("module"))
        unit = clean(r.get("unit")) or module
        variant = clean(r.get("variant"))
        item_no = clean(r.get("item"))
        att_id = clean(r.get("attempt_id"))
        flags: list[str] = []
        if exam == "待确认":
            flags.append("卷别待确认")
        att = att_by_id.get(att_id)
        if att is None and att_id:
            flags.append("缺关联尝试")
        elif att is not None:
            for f in link_fields:
                if clean(r.get(f)) != clean(att.get(f)):
                    mismatch_count += 1
                    flags.append(f"字段错配:{f}")
                    break
        err_grp = clean(r.get("error_group"))
        ev_token = f"group:{err_grp}" if (module == "新题型" and err_grp) else f"item:{item_no}"
        ev_key = (exam, year, module, unit, variant, ev_token)
        event_keys.add(ev_key)
        redo = clean(r.get("redo_status")) or "未重做"
        if redo != "重做已对":
            pending_event_keys.add(ev_key)
        exam_label = {"en1": "英语一", "en2": "英语二"}.get(exam, exam)
        title = f"{year} {unit}" + (f"（{variant}）" if variant else "") + f" · 第{item_no}题"
        handoff = f"只复核 {exam_label} {year} {module} {unit} 第{item_no}题，先给原文证据和错因判断，暂不保存。"
        body_lines = [
            f"- **题型**：{clean(r.get('item_type')) or '未标'}",
            f"- **结果**：{clean(r.get('result')) or '未标'}",
            f"- **根因 / 细因**：{clean(r.get('root_cause')) or '未标'} / {clean(r.get('detail_cause')) or '未标'}",
        ]
        if clean(r.get("issue_details")):
            body_lines.append(f"- **失分细节**：{clean(r.get('issue_details'))}")
        if clean(r.get("lesson")):
            body_lines.append(f"- **教训**：{clean(r.get('lesson'))}")
        if clean(r.get("error_group")):
            body_lines.append(f"- **事件组**：{clean(r.get('error_group'))}")
        items.append(
            {
                "id": f"reading-{len(items)}",
                "subject": "reading",
                "title": title,
                "exam": exam,
                "exam_label": exam_label,
                "year": year,
                "module": module,
                "unit": unit,
                "variant": variant,
                "item_no": item_no,
                "status": redo,
                "root_cause": clean(r.get("root_cause")),
                "detail_cause": clean(r.get("detail_cause")),
                "result": clean(r.get("result")),
                "error_group": clean(r.get("error_group")),
                "lesson": clean(r.get("lesson")),
                "date": clean(r.get("date"))[:10],
                "needs_review": redo != "重做已对",
                "stem_md": "",
                "body_md": "\n".join(body_lines),
                "source_label": f"errors.csv / attempt:{att_id or '-'}",
                "flags": flags,
                "handoff": handoff,
            }
        )
        pd = _parse_date(r.get("date", ""))
        if pd and pd <= as_of:
            events.append({"date": pd.isoformat(), "subject": "reading", "kind": "error"})

    if mismatch_count:
        warnings.append(f"阅读库发现 {mismatch_count} 条 errors.csv 与 attempts.csv 关联字段不一致，请运行 stats.py validate。")

    status = "ok" if (items or attempts) else ("unavailable" if legacy_header else "empty")
    return {
        "subject": "reading",
        "status": status,
        "items": items,
        "events": events,
        "warnings": warnings,
        "meta": {
            "attempts_count": len(attempts),
            "events_count": len(event_keys),
            "pending_events_count": len(pending_event_keys),
            "attempt_scores": attempt_scores,
        },
    }


def load_vocab(store_dir: Path | None, tracker: SourceTracker, as_of: date) -> dict[str, Any]:
    if store_dir is None or not store_dir.is_dir():
        tracker.record_missing("vocab:dir")
        return _empty_result("vocab", "unavailable")

    warnings: list[str] = []
    pending_dir = store_dir / ".grade-pending"
    if pending_dir.exists():
        p_manifest = pending_dir / "manifest.json"
        if p_manifest.is_file():
            tracker.record_bytes("vocab:.grade-pending/manifest.json", p_manifest.read_bytes())
        else:
            tracker.record_state("vocab:.grade-pending", "present")
        warnings.append("难词库存在未决评分事务 .grade-pending；请先运行 review.py recover-grade 核对恢复。")
    else:
        tracker.record_state("vocab:.grade-pending", "absent")

    vp = store_dir / "vocab.csv"
    lp = store_dir / "review_log.csv"
    if not vp.is_file():
        tracker.record_missing("vocab:vocab.csv")
        return _empty_result("vocab", "unavailable", warnings)

    try:
        _, words = tracker.read_csv_rows(vp, "vocab:vocab.csv")
    except (OSError, UnicodeDecodeError) as exc:
        warnings.append(f"难词 vocab.csv 读取失败：{exc}")
        return _empty_result("vocab", "unavailable", warnings)

    logs: list[dict[str, str]] = []
    if lp.is_file():
        try:
            _, logs = tracker.read_csv_rows(lp, "vocab:review_log.csv")
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"难词 review_log.csv 读取失败：{exc}")
    else:
        tracker.record_missing("vocab:review_log.csv")

    logs_by_word: dict[str, list[dict[str, str]]] = defaultdict(list)
    events: list[dict[str, Any]] = []
    first_total = 0
    first_problem = 0
    repair_total = 0
    seen_session_keys: set[tuple[str, str, str]] = set()
    dup_logs = 0

    for lg in logs:
        nw = _norm_word(lg.get("word", ""))
        raw_phase = clean(lg.get("phase")).lower()
        if raw_phase in {"first", "repair"}:
            phase = raw_phase
        else:
            phase = _infer_vocab_phase(clean(lg.get("quiz_type")))
        sess = clean(lg.get("session_id"))
        if sess:
            sk = (sess, nw, phase)
            if sk in seen_session_keys:
                dup_logs += 1
            seen_session_keys.add(sk)
        res = clean(lg.get("result")).lower()
        res = {"correct": "mastered", "wrong": "missed"}.get(res, res)
        ts = clean(lg.get("timestamp"))
        pd = _parse_date(ts)
        if phase == "first":
            first_total += 1
            if res in {"uncertain", "missed"}:
                first_problem += 1
            if pd and pd <= as_of:
                events.append({"date": pd.isoformat(), "subject": "vocab", "kind": "first"})
        else:
            repair_total += 1
        logs_by_word[nw].append(
            {
                "date": ts[:10],
                "phase": phase,
                "result": res,
                "quiz_type": clean(lg.get("quiz_type")) or "meaning",
                "error_type": clean(lg.get("error_type")),
            }
        )

    if dup_logs:
        warnings.append(f"难词日志检测到 {dup_logs} 条同会话重复记录，请运行 review.py validate。")

    items: list[dict[str, Any]] = []
    bad_dates = 0
    for r in words:
        w = clean(r.get("word"))
        if not w:
            continue
        nw = _norm_word(w)
        nxt_raw = clean(r.get("next_review"))
        nxt_d = _parse_date(nxt_raw)
        if nxt_raw and nxt_d is None:
            bad_dates += 1
            is_due = False
            flags = ["日期格式异常"]
        else:
            is_due = nxt_d is None or nxt_d <= as_of
            flags = []
        errs = list(
            dict.fromkeys(
                x.strip()
                for x in re.split(r"[|,;]", clean(r.get("error_types")))
                if x.strip() and x.strip() != "无"
            )
        )
        w_logs = logs_by_word.get(nw, [])
        body_lines = [
            f"- **释义**：{clean(r.get('meaning')) or '未填'}",
            f"- **词性**：{clean(r.get('pos')) or '-'}",
            f"- **熟练度**：{clean(r.get('level')) or '新词'}",
            f"- **易错类型**：{'、'.join(errs) if errs else '无'}",
            f"- **下次复习**：{nxt_raw or '待排（到期）'}",
        ]
        if clean(r.get("mnemonic")):
            body_lines.append(f"- **助记**：{clean(r.get('mnemonic'))}")
        if clean(r.get("example")):
            body_lines.append(f"- **例句**：{clean(r.get('example'))}")
        if w_logs:
            recent_lines = [f"  - {x['date']} [{x['phase']}/{x['quiz_type']}] {x['result']}" for x in w_logs[-6:]]
            body_lines.append("- **近期记录**：\n" + "\n".join(recent_lines))

        items.append(
            {
                "id": f"vocab-{len(items)}",
                "subject": "vocab",
                "title": w,
                "meaning": clean(r.get("meaning")),
                "pos": clean(r.get("pos")),
                "status": clean(r.get("level")) or "新词",
                "error_types": errs,
                "source": clean(r.get("source")),
                "next_review": nxt_raw,
                "added_date": clean(r.get("added_date"))[:10],
                "date": clean(r.get("updated_date") or r.get("added_date"))[:10],
                "is_due": is_due,
                "needs_review": is_due,
                "review_count": int(clean(r.get("review_count")) or "0") if clean(r.get("review_count")).isdigit() else 0,
                "stem_md": "",
                "body_md": "\n".join(body_lines),
                "source_label": "vocab.csv",
                "flags": flags,
                "handoff": f"复习难词 `{w}`（按辨认优先方式出题，先不剧透释义）。",
            }
        )
        added_d = _parse_date(r.get("added_date", ""))
        if added_d and added_d <= as_of:
            events.append({"date": added_d.isoformat(), "subject": "vocab", "kind": "added"})

    if bad_dates:
        warnings.append(f"难词表有 {bad_dates} 条 next_review 日期无效，未计入到期数。")

    return {
        "subject": "vocab",
        "status": "ok" if items else "empty",
        "items": items,
        "events": events,
        "warnings": warnings,
        "meta": {
            "first_total": first_total,
            "first_problem": first_problem,
            "repair_total": repair_total,
        },
    }


def load_writing(store_dir: Path | None, tracker: SourceTracker, as_of: date) -> dict[str, Any]:
    if store_dir is None or not store_dir.is_dir():
        tracker.record_missing("writing:dir")
        return _empty_result("writing", "unavailable")

    rp = store_dir / "records.csv"
    if not rp.is_file():
        tracker.record_missing("writing:records.csv")
        return _empty_result("writing", "unavailable")

    warnings: list[str] = []
    try:
        _, rows = tracker.read_csv_rows(rp, "writing:records.csv")
    except (OSError, UnicodeDecodeError) as exc:
        warnings.append(f"作文 records.csv 读取失败：{exc}")
        return _empty_result("writing", "unavailable", warnings)

    if not rows:
        return _empty_result("writing", "empty", warnings)

    items: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    bad_scores = 0
    for idx, r in enumerate(rows, start=2):
        score_num, score_disp, score_ok = _parse_score_safe(r.get("score", ""))
        flags: list[str] = []
        if not score_ok:
            bad_scores += 1
            flags.append("分数异常")
        issues = list(dict.fromkeys(x.strip() for x in clean(r.get("issues")).split(";") if x.strip()))
        year = clean(r.get("year"))
        part = clean(r.get("part"))
        tpl = clean(r.get("template"))
        raw_exam = clean(r.get("exam"))
        exam = _canon_en_exam(raw_exam)
        exam_label = {"en1": "英语一", "en2": "英语二"}.get(exam, exam)
        title = f"{year or '未标年份'} Part {part or '?'}" + (f"（模板 {tpl}）" if tpl and tpl != "none" else "")
        body_lines = [
            f"- **日期**：{clean(r.get('date')) or '-'}",
            f"- **字数**：{clean(r.get('words')) or '-'}",
            f"- **练习估分**：{score_disp or '未填'}（不自动推断卷别与满分）",
            f"- **问题类型**：{'、'.join(issues) if issues else '无'}",
            f"- **下次重点**：{clean(r.get('focus')) or '-'}",
        ]
        if exam_label:
            body_lines.insert(1, f"- **卷别**：{exam_label}")
        if clean(r.get("note")):
            body_lines.append(f"- **备注**：{clean(r.get('note'))}")
        items.append(
            {
                "id": f"writing-{idx - 2}",
                "subject": "writing",
                "title": title,
                "exam": exam,
                "exam_label": exam_label,
                "year": year,
                "part": part,
                "template": tpl,
                "words": int(clean(r.get("words"))) if clean(r.get("words")).isdigit() else 0,
                "score": score_num,
                "score_display": score_disp,
                "status": f"Part {part}" if part else "未标",
                "issues": issues,
                "focus": clean(r.get("focus")),
                "date": clean(r.get("date"))[:10],
                "needs_review": False,
                "stem_md": "",
                "body_md": "\n".join(body_lines),
                "source_label": f"records.csv 行 {idx}",
                "flags": flags,
                "handoff": f"回顾 {title} 作文记录（重点：{clean(r.get('focus')) or '按原题复核'}），先给分析，不改文件不记账。",
            }
        )
        pd = _parse_date(r.get("date", ""))
        if pd and pd <= as_of:
            events.append({"date": pd.isoformat(), "subject": "writing", "kind": "essay"})

    if bad_scores:
        warnings.append(f"作文 records.csv 有 {bad_scores} 行 score 异常，已跳过其均值统计。")

    return {"subject": "writing", "status": "ok", "items": items, "events": events, "warnings": warnings, "meta": {}}


def load_politics(store_dir: Path | None, tracker: SourceTracker, as_of: date) -> dict[str, Any]:
    if store_dir is None or not store_dir.is_dir():
        tracker.record_missing("politics:dir")
        return _empty_result("politics", "unavailable")

    warnings: list[str] = []
    # Pick either data/ layout or flat legacy layout as a single coherent unit.
    sub_dir = store_dir / "data"
    if (sub_dir / "questions.csv").is_file():
        data_dir = sub_dir
        prefix = "politics:data"
    elif (store_dir / "questions.csv").is_file():
        data_dir = store_dir
        prefix = "politics:flat"
    else:
        tracker.record_missing("politics:questions.csv")
        return _empty_result("politics", "unavailable")

    try:
        _, q_rows = tracker.read_csv_rows(data_dir / "questions.csv", f"{prefix}/questions.csv")
    except (OSError, UnicodeDecodeError) as exc:
        warnings.append(f"政治 questions.csv 读取失败：{exc}")
        return _empty_result("politics", "unavailable", warnings)

    a_rows: list[dict[str, str]] = []
    ap = data_dir / "attempts.csv"
    if ap.is_file():
        try:
            _, a_rows = tracker.read_csv_rows(ap, f"{prefix}/attempts.csv")
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"政治 attempts.csv 读取失败：{exc}")
    else:
        tracker.record_missing(f"{prefix}/attempts.csv")

    summary_md = ""
    sp = data_dir / "summary.md"
    if sp.is_file():
        try:
            summary_md = tracker.read_text(sp, f"{prefix}/summary.md")
        except (OSError, UnicodeDecodeError):
            pass
    else:
        tracker.record_missing(f"{prefix}/summary.md")

    latest_wrong_redo_date: dict[str, str] = {}
    for a in a_rows:
        if clean(a.get("attempt_type")) == "redo" and clean(a.get("performance")) in {"单选误选", "多选漏选", "多选错选", "多选漏且错"}:
            aqid = clean(a.get("question_id"))
            ad = clean(a.get("timestamp"))[:10]
            if aqid and (aqid not in latest_wrong_redo_date or ad > latest_wrong_redo_date[aqid]):
                latest_wrong_redo_date[aqid] = ad
    events: list[dict[str, Any]] = []
    for a in a_rows:
        pd = _parse_date(clean(a.get("timestamp")))
        if pd and pd <= as_of:
            events.append({"date": pd.isoformat(), "subject": "politics", "kind": clean(a.get("attempt_type")) or "attempt"})

    items: list[dict[str, Any]] = []
    status_only_cnt = 0
    for r in q_rows:
        qid = clean(r.get("question_id"))
        if not qid:
            continue
        source_val = clean(r.get("source"))
        raw_kind = clean(r.get("source_kind"))
        if not raw_kind:
            skind = "模拟题" if clean(r.get("paper_no")) else ("肖1000" if source_val == "肖1000" else "习题集")
        elif raw_kind == "肖1000" and source_val != "肖1000":
            skind = "习题集"
        else:
            skind = raw_kind
        is_mock = skind == "模拟题"
        redo = clean(r.get("redo_status")) or "未重做"
        flags: list[str] = []
        if not is_mock and redo == "重做仍错" and (
            qid not in latest_wrong_redo_date
            or (clean(r.get("last_redo_date")) and clean(r.get("last_redo_date"))[:10] > latest_wrong_redo_date[qid])
        ):
            status_only_cnt += 1
            flags.append("待补重做证据")
        if is_mock:
            title = f"{clean(r.get('source_version'))} {clean(r.get('source'))} {clean(r.get('paper_no'))} {clean(r.get('qtype'))}第{clean(r.get('question_no'))}题"
        else:
            title = f"{clean(r.get('source'))} {clean(r.get('subject'))} {clean(r.get('source_chapter'))} {clean(r.get('qtype'))}第{clean(r.get('question_no'))}题"
        body_lines = [
            f"- **来源类型**：{skind}（{clean(r.get('source'))}）",
            f"- **考点**：{clean(r.get('confirmed_concept')) or '-'}",
            f"- **根因 / 表现**：{clean(r.get('root_cause')) or '-'} / {clean(r.get('performance')) or '-'}",
            f"- **我的答案 / 正确答案**：{clean(r.get('my_answer')) or '-'} / {clean(r.get('correct_answer')) or '-'}",
            f"- **教训**：{clean(r.get('lesson')) or '-'}",
        ]
        if clean(r.get("analysis")):
            body_lines.append("\n**依据与辨析**\n\n" + clean(r.get("analysis")))
        if clean(r.get("event_context")):
            body_lines.append("\n**时政事件**\n\n" + clean(r.get("event_context")))
        items.append(
            {
                "id": f"politics-{len(items)}",
                "subject": "politics",
                "title": title,
                "pol_subject": clean(r.get("subject")),
                "source_kind": skind,
                "source": clean(r.get("source")),
                "qtype": clean(r.get("qtype")),
                "concept": clean(r.get("confirmed_concept")),
                "root_cause": clean(r.get("root_cause")),
                "performance": clean(r.get("performance")),
                "status": redo,
                "wrong_count": int(clean(r.get("wrong_count"))) if clean(r.get("wrong_count")).isdigit() else 0,
                "attempt_count": int(clean(r.get("attempt_count"))) if clean(r.get("attempt_count")).isdigit() else 0,
                "date": clean(r.get("last_seen") or r.get("first_seen"))[:10],
                "needs_review": redo in {"未重做", "重做仍错"} or clean(r.get("performance")) in {"蒙对", "犹豫后对"},
                "stem_md": clean(r.get("question_text")),
                "body_md": "\n".join(body_lines),
                "source_label": f"{prefix.split(':')[1]}/questions.csv",
                "flags": flags,
                "handoff": f"只复核政治题「{title}」（ID：{qid}），先辨析选项和依据，暂不入库。",
            }
        )

    if status_only_cnt:
        warnings.append(f"政治库有 {status_only_cnt} 道习题集题目仅改状态为「重做仍错」，缺少 redo 作答证据，未计入正式总结。")

    return {
        "subject": "politics",
        "status": "ok" if items else "empty",
        "items": items,
        "events": events,
        "warnings": warnings,
        "meta": {"attempts_count": len(a_rows), "summary_md": summary_md, "status_only_redo": status_only_cnt},
    }


# >>> SHARED: advance_rule >>>
def _may_advance(*, correct: bool, independent: bool, first_today: bool, due: bool) -> bool:
    """Whether an answer may move the next review further out; a miss is scheduled by the caller at once."""
    return correct and independent and first_today and due
# <<< SHARED: advance_rule <<<


def _summarize_major_question(q: dict[str, Any], evs: list[dict[str, Any]], intervals: list[int]) -> dict[str, Any]:
    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in evs:
        by_day[str(e.get("date", ""))[:10]].append(e)
    history = []
    for when, entries in sorted(by_day.items()):
        worst = max(entries, key=lambda e: MAJOR_RATINGS.get(clean(e.get("rating")), 0))
        history.append(
            {
                "date": when,
                "rating": clean(worst.get("rating")),
                "complete": any(bool(e.get("complete")) for e in entries),
                "issue": "；".join(dict.fromkeys(clean(e.get("issue")) for e in entries if clean(e.get("issue")))),
            }
        )
    cur_ver = q.get("version", 1)
    current: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in evs:
        if e.get("version", cur_ver) == cur_ver:
            current[str(e.get("date", ""))[:10]].append(e)
    level = -1
    completed = 0
    due = clean(q.get("changed_on"))[:10]
    recent = ""
    for when, entries in sorted(current.items()):
        rating = max((clean(e.get("rating")) for e in entries), key=lambda x: MAJOR_RATINGS.get(x, 0))
        full = any(bool(e.get("complete")) for e in entries)
        if not full and rating == "熟练":
            continue
        recent = rating
        completed += full
        if rating == "熟练":
            # Same rule as kaoyan-major-recite summarize(); entries are already merged per day.
            if not _may_advance(correct=True, independent=True, first_today=True, due=when >= due):
                continue
            level = min(level + 1, len(intervals) - 1)
        elif rating == "忘记":
            level = -1
        interval = intervals[max(level, 0)] if rating == "熟练" else 1
        pd = _parse_date(when)
        if pd is not None:
            due = (pd + timedelta(days=interval)).isoformat()
    state = clean(q.get("state")) or "未开始"
    if state not in {"暂停", "待核对"}:
        state = "待复习" if current else "未开始"
    return {
        "state": state,
        "rating": recent,
        "next_review": due,
        "review_count": sum(1 for h in history if h["complete"]),
        "problem_count": sum(1 for h in history if h["rating"] != "熟练"),
        "version_reviews": completed,
        "history": history[-6:],
    }


def load_major(store_path: Path | None, tracker: SourceTracker, as_of: date) -> dict[str, Any]:
    if store_path is None or not store_path.is_file():
        tracker.record_missing("major:recite-store.json")
        return _empty_result("major", "unavailable")

    warnings: list[str] = []
    major_lock = store_path.with_suffix(store_path.suffix + ".lock").exists()
    tracker.record_state("major:recite-store.json.lock", "present" if major_lock else "absent")
    if major_lock:
        warnings.append("专业课背诵台账存在 .lock 文件，可能有写入进行中；建议稍后重新构建。")
    try:
        store = json.loads(tracker.read_text(store_path, "major:recite-store.json"))
    except (OSError, json.JSONDecodeError) as exc:
        warnings.append(f"专业课台账解析失败：{exc}")
        return _empty_result("major", "unavailable", warnings)
    if not isinstance(store, dict):
        warnings.append("专业课台账根对象必须是 JSON 字典。")
        return _empty_result("major", "unavailable", warnings)

    questions = store.get("questions") if isinstance(store.get("questions"), dict) else {}
    raw_events = store.get("events") if isinstance(store.get("events"), list) else []
    replaced = {e.get("supersedes") for e in raw_events if isinstance(e, dict) and e.get("supersedes")}
    effective = [e for e in raw_events if isinstance(e, dict) and e.get("id") not in replaced]
    intervals = store.get("intervals")
    if not (isinstance(intervals, list) and intervals and all(type(x) is int and x > 0 for x in intervals)):
        intervals = [1, 3, 7, 14, 30]

    ev_by_q: dict[str, list[dict[str, Any]]] = defaultdict(list)
    events: list[dict[str, Any]] = []
    for e in effective:
        qid = clean(e.get("qid"))
        if qid:
            ev_by_q[qid].append(e)
        pd = _parse_date(str(e.get("date", "")))
        if pd and pd <= as_of:
            events.append({"date": pd.isoformat(), "subject": "major", "kind": clean(e.get("rating")) or "event"})

    if not questions:
        return _empty_result("major", "empty", warnings)

    items: list[dict[str, Any]] = []
    qid_to_item_id: dict[str, str] = {}
    for qid, q in sorted(questions.items()):
        if not isinstance(q, dict):
            continue
        s = _summarize_major_question(q, ev_by_q.get(qid, []), intervals)
        next_d = _parse_date(s["next_review"])
        is_active = s["state"] not in {"暂停", "待核对"}
        is_due = is_active and s["state"] == "待复习" and next_d is not None and next_d <= as_of
        body_lines = [
            f"- **章节 / 题型**：{clean(q.get('chapter')) or '-'} / {clean(q.get('kind')) or '-'}",
            f"- **状态 / 当前版本**：{s['state']} / v{q.get('version', 1)}",
            f"- **历史复习日 / 本版完成**：{s['review_count']} / {s['version_reviews']}",
            f"- **历史问题日**：{s['problem_count']}",
            f"- **下次复习**：{s['next_review'] if is_active else '-'}",
        ]
        if clean(q.get("answer")):
            body_lines.append("\n**参考答案**\n\n" + clean(q.get("answer")))
        if s["history"]:
            body_lines.append("\n**近期自评**\n" + "\n".join(f"- {h['date']}：{h['rating']}" + ("（半题）" if not h["complete"] else "") + (f"｜{h['issue']}" if h["issue"] else "") for h in s["history"]))
        uid = f"major-{len(items)}"
        qid_to_item_id[qid] = uid
        items.append(
            {
                "id": uid,
                "qid": qid,
                "subject": "major",
                "title": clean(q.get("title")) or qid,
                "chapter": clean(q.get("chapter")) or "未分章",
                "kind": clean(q.get("kind")) or "其他",
                "version": q.get("version", 1),
                "status": s["state"],
                "rating": s["rating"],
                "next_review": s["next_review"] if is_active else "",
                "review_count": s["review_count"],
                "version_reviews": s["version_reviews"],
                "problem_count": s["problem_count"],
                "date": (s["history"][-1]["date"] if s["history"] else clean(q.get("changed_on"))[:10]),
                "is_due": is_due,
                "needs_review": is_due or (is_active and s["problem_count"] > 0),
                "stem_md": clean(q.get("question")),
                "body_md": "\n".join(body_lines),
                "source_label": f"recite-store.json / {qid}",
                "flags": ["待核对"] if s["state"] == "待核对" else (["暂停"] if s["state"] == "暂停" else []),
                "handoff": f"抽查专业课「{clean(q.get('title')) or qid}」（ID：{qid}，基线 v{q.get('version', 1)}），闭卷提问先不剧透答案。",
            }
        )

    # Read ONLY already saved plans matching as_of (never generates a new plan).
    plans = store.get("plans") if isinstance(store.get("plans"), dict) else {}
    today_plan = None
    latest = _latest_plan_for_day(plans, as_of)
    if latest is not None:
        plan_id = clean(latest.get("plan_id"))
        plan_date = clean(latest.get("date"))[:10]
        plan_tasks = []
        for t in (latest.get("tasks") or []):
            if not isinstance(t, dict):
                continue
            t_qid = clean(t.get("id"))
            done, has_partial = _task_completion_state(t, plan_id, plan_date, ev_by_q.get(t_qid, []))
            plan_tasks.append(
                {
                    "item_id": qid_to_item_id.get(t_qid, ""),
                    "qid": t_qid,
                    "title": clean(t.get("title")),
                    "minutes": t.get("minutes", 0),
                    "whole": bool(t.get("whole", True)),
                    "version": t.get("version"),
                    "done": done,
                    "has_partial": has_partial,
                    "done_source": "台账已确认" if done else "",
                }
            )
        today_plan = {
            "plan_id": plan_id,
            "date": plan_date,
            "minutes": latest.get("minutes", 0),
            "tasks": plan_tasks,
        }

    return {
        "subject": "major",
        "status": "ok",
        "items": items,
        "events": events,
        "warnings": warnings,
        "meta": {"today_plan": today_plan, "intervals": intervals},
    }


def _task_completion_state(
    task: dict[str, Any], plan_id: str, plan_date: str, q_events: list[dict[str, Any]]
) -> tuple[bool, bool]:
    """Return (done, has_partial) matching task version, plan_id, date, and scope."""
    task_ver = task.get("version")
    matched = [
        e
        for e in q_events
        if clean(e.get("date"))[:10] == plan_date
        and e.get("version") == task_ver
        and clean(e.get("plan_id")) == plan_id
    ]
    if bool(task.get("whole", True)):
        done = any(bool(e.get("complete")) for e in matched)
        has_partial = (not done) and any(not bool(e.get("complete")) for e in matched)
        return done, has_partial
    done = any(clean(e.get("plan_id")) == plan_id or bool(e.get("complete")) for e in matched)
    return done, False


def _latest_plan_for_day(plans: dict[str, Any], as_of: date) -> dict[str, Any] | None:
    # Align with kaoyan-major-recite export-md scope=today: max(reversed(plans), key=date)
    # picks the most recently saved plan matching as_of.
    today_candidates = [
        p for p in plans.values()
        if isinstance(p, dict) and clean(p.get("date"))[:10] == as_of.isoformat()
    ]
    return today_candidates[-1] if today_candidates else None


def _validate_weekly_manifest(manifest: dict[str, Any]) -> list[str]:
    return _validate_manifest_structure(manifest)


def _validate_weekly_page(manifest: dict[str, Any], page_text: str) -> list[str]:
    return _validate_weekly_page_core(manifest, page_text, include_structure=True)


def load_weekly(output_dir: Path, tracker: SourceTracker, as_of: date, cooldown_days: int) -> dict[str, Any]:
    if not output_dir.is_dir():
        tracker.record_missing("weekly:dir")
        return {"status": "unavailable", "sheets": [], "cooldown": [], "warnings": [], "events": []}

    manifest_files = [p for p in sorted(output_dir.glob("manifest-*.json")) if FORMAL_MANIFEST_RE.match(p.name)]
    page_files = sorted(output_dir.glob("weekly-review-*.md"))
    tracker.record_state(
        "weekly:listing",
        ",".join([p.name for p in manifest_files] + [p.name for p in page_files]),
    )
    manifests = {p.name.removeprefix("manifest-").removesuffix(".json"): p for p in manifest_files}
    pages = {p.name.removeprefix("weekly-review-").removesuffix(".md"): p for p in page_files}
    suffixes = sorted(set(manifests) | set(pages))
    if not suffixes:
        return {"status": "empty", "sheets": [], "cooldown": [], "warnings": [], "events": []}

    warnings: list[str] = []
    sheets: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    cooldown_latest: dict[str, str] = {}
    cutoff = as_of - timedelta(days=cooldown_days) if cooldown_days > 0 else None

    for suf in reversed(suffixes):
        mp = manifests.get(suf)
        pp = pages.get(suf)
        m_data = None
        p_text = ""
        if mp is not None:
            try:
                m_data = json.loads(tracker.read_text(mp, f"weekly:manifest-{suf}.json"))
            except (OSError, json.JSONDecodeError) as exc:
                warnings.append(f"周练清单解析失败：manifest-{suf}.json（{exc}）")
        is_plan = isinstance(m_data, dict) and m_data.get("artifact_kind") == "plan"
        if is_plan and pp is None:
            continue
        if pp is not None:
            try:
                p_text = tracker.read_text(pp, f"weekly:weekly-review-{suf}.md")
            except (OSError, UnicodeDecodeError) as exc:
                warnings.append(f"周练卷读取失败：weekly-review-{suf}.md（{exc}）")

        val_errs: list[str] = []
        manifest_valid = False
        cooldown_valid = False
        if is_plan:
            val_errs = ["清单为预览计划（artifact_kind=plan），不计入冷却或正式卷"]
        elif isinstance(m_data, dict) and pp is not None:
            m_errs = _validate_manifest_structure(m_data)
            norm_page = p_text.replace("\r\n", "\n").replace("\r", "\n")
            if ANSWER_DIVIDER not in norm_page:
                val_errs = m_errs + [f"缺少答案分隔标题：{ANSWER_DIVIDER}"]
            else:
                cooldown_valid = not m_errs
                val_errs = _validate_weekly_page(m_data, p_text)
            manifest_valid = not val_errs
        elif isinstance(m_data, dict) and pp is None:
            m_errs = _validate_manifest_structure(m_data)
            val_errs = m_errs + ["卷页缺失（未计入冷却）"]
        elif m_data is None and pp is not None:
            val_errs = ["清单缺失（无法确认冷却状态）"]
        elif m_data is not None:
            val_errs = ["清单格式无效（不是 JSON 对象）"]

        gen_date_raw = m_data.get("generated_date") if isinstance(m_data, dict) else suf[:10]
        gen_date = clean(gen_date_raw)[:10]
        strict_gen_ok = isinstance(gen_date_raw, str) and bool(_WEEKLY_ISO_DATE_RE.fullmatch(gen_date_raw))
        pd = _parse_date(gen_date_raw) if (isinstance(m_data, dict) and strict_gen_ok) else (_parse_date(gen_date) if not isinstance(m_data, dict) else None)
        if not is_plan and pd and pd <= as_of and isinstance(m_data, dict) and cooldown_valid:
            events.append({"date": pd.isoformat(), "subject": "weekly", "kind": "sheet"})
            if cutoff is not None and pd > cutoff:
                raw_sids = m_data.get("selected_ids")
                if isinstance(raw_sids, list):
                    for uid in raw_sids:
                        us = _normalize_uid(clean(uid))
                        if us and (us not in cooldown_latest or pd.isoformat() > cooldown_latest[us]):
                            cooldown_latest[us] = pd.isoformat()
        elif isinstance(m_data, dict) and not cooldown_valid and not is_plan:
            warnings.append(f"周练清单 manifest-{suf}.json 校验未通过（已跳过冷却计数）：{val_errs[0] if val_errs else '格式异常'}")

        practice_items: list[dict[str, Any]] = []
        if not is_plan and isinstance(m_data, dict) and pp is not None and not val_errs:
            raw_labels = m_data.get("section_labels")
            labels = raw_labels if isinstance(raw_labels, dict) else {}
            raw_sections = m_data.get("sections")
            sections_map = raw_sections if isinstance(raw_sections, dict) else {}
            section_index = 0
            for bkey, arr in sections_map.items():
                if not isinstance(arr, list) or not arr:
                    continue
                section_index += 1
                sec_label = clean(labels.get(bkey)) or bkey
                for sec_item_idx, it in enumerate(arr, 1):
                    if not isinstance(it, dict):
                        continue
                    practice_items.append(
                        {
                            "uid": clean(it.get("uid")),
                            "section": sec_label,
                            "section_index": section_index,
                            "section_item_index": sec_item_idx,
                            "title": clean(it.get("title")),
                            "prompt": str(it.get("prompt") or ""),
                            "answer_note": str(it.get("answer_note") or ""),
                            "answer_version": it.get("answer_version"),
                        }
                    )

        sheets.append(
            {
                "id": f"weekly-{suf}",
                "suffix": suf,
                "date": gen_date,
                "total": int(m_data["total_selected"]) if isinstance(m_data, dict) and type(m_data.get("total_selected")) is int else 0,
                "cooldown_days": m_data["cooldown_days"] if isinstance(m_data, dict) and type(m_data.get("cooldown_days")) is int else cooldown_days,
                "skipped_in_cooldown": m_data["skipped_in_cooldown"] if isinstance(m_data, dict) and type(m_data.get("skipped_in_cooldown")) is int else 0,
                "includes_other_exams": bool(m_data.get("includes_other_exams", False)) if isinstance(m_data, dict) else False,
                "status": "valid" if (not is_plan and isinstance(m_data, dict) and pp is not None and not val_errs) else "warning",
                "issues": val_errs,
                "has_manifest": mp is not None,
                "has_page": pp is not None,
                "practice_items": practice_items,
            }
        )

    cooldown_rows: list[dict[str, Any]] = []
    if cooldown_days > 0:
        for uid, gdate in sorted(cooldown_latest.items(), key=lambda kv: (-_parse_date(kv[1]).toordinal(), kv[0])):
            gd = _parse_date(gdate)
            rel = (gd + timedelta(days=cooldown_days)).isoformat() if gd else ""
            cooldown_rows.append({"uid": uid, "generated_date": gdate, "release_date": rel, "cooldown_days": cooldown_days})

    return {
        "status": "ok",
        "sheets": sheets,
        "cooldown": cooldown_rows,
        "warnings": warnings,
        "events": events,
    }
