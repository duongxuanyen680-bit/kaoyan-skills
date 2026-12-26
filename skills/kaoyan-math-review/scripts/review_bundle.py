#!/usr/bin/env python3
"""Validate concise Math attempts; plan and reconcile bounded local-store changes."""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

ERROR_TYPES = {
    "没有思路",
    "方向正确但中途卡住",
    "能做但路线低效",
    "条件、概念或计算错误",
    "看懂答案但无法独立复现",
    "条件变化后失效",
}

DEEP_CAUSES = {
    "结构识别",
    "条件—方法映射",
    "定理边界",
    "路线选择",
    "逆向构造",
    "抽象—具体转换",
    "计算自检",
    "被动理解或迁移失败",
}

MASTERY_LEVELS = {
    "A｜稳定掌握",
    "B｜基本掌握但不稳定",
    "C｜被动理解",
    "D｜结构缺失",
}

RECURRENCE_STATES = {
    "首次出现",
    "仍在重复",
    "有所改善但未稳定",
    "已通过新题验证",
}

class ValidationError(Exception):
    def __init__(self, errors: Iterable[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))

def load_json(path: str | Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError([f"cannot read JSON {path}: {exc}"]) from exc
    if not isinstance(value, dict):
        raise ValidationError([f"{path}: top-level value must be an object"])
    return value

def dump_json(path: str | Path, value: Any) -> None:
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def sha256_json(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text(payload)

def nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())

def strip_link_targets(text: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)

def validate_visible_purity(text: str, where: str, errors: list[str]) -> None:
    visible = strip_link_targets(text)
    patterns = (
        (r"(?i)evidence\s+audit", "Evidence audit"),
        (r"F[12]\{", "mechanism fingerprint"),
        (r"\b(?:PDF\d+\.P\d+\.B\d+|HIDX\.|HFULL\.|HISTORY\.(?:NONE|SEARCH))", "internal evidence identifier"),
        (r"kaoyan-math-(?:review-bundle|analysis-handoff|history-match|write-manifest)", "protocol text"),
        (r"(?i)(?:[A-Z]:\\|/tmp/|AppData\\Local\\Temp)", "local path"),
        (r"!\[[^\]]*\]\([^)]*\)", "image"),
        (r"```|`", "code fence or backtick"),
    )
    for pattern, label in patterns:
        if re.search(pattern, visible):
            errors.append(f"{where} exposes {label}")

def _is_escaped(text: str, pos: int) -> bool:
    bs = 0
    i = pos - 1
    while i >= 0 and text[i] == "\\":
        bs += 1
        i -= 1
    return (bs % 2) == 1

def _find_unescaped(text: str, needle: str, start: int) -> int:
    pos = start
    while True:
        idx = text.find(needle, pos)
        if idx < 0:
            return -1
        if not _is_escaped(text, idx):
            return idx
        pos = idx + 1

def math_spans(text: str, where: str, errors: list[str]) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    index = 0
    while index < len(text):
        if text.startswith("$$", index) and not _is_escaped(text, index):
            end = _find_unescaped(text, "$$", index + 2)
            if end < 0:
                errors.append(f"{where} has an unclosed display-math delimiter")
                return spans
            spans.append((index, end + 2, text[index + 2 : end]))
            index = end + 2
        elif text[index] == "$" and not _is_escaped(text, index):
            end = _find_unescaped(text, "$", index + 1)
            if end < 0:
                errors.append(f"{where} has an unclosed inline-math delimiter")
                return spans
            spans.append((index, end + 1, text[index + 1 : end]))
            index = end + 1
        else:
            index += 1
    return spans

def validate_math_markdown(text: str, where: str, errors: list[str]) -> None:
    spans = math_spans(text, where, errors)
    for start, end, inner in spans:
        if re.search(r"[\u4e00-\u9fff]", inner):
            errors.append(f"{where} contains Chinese prose inside math delimiters")
        if text[start : start + 2] != "$$" and re.search(
            r"\\(?:frac|int|sum|prod|sqrt|begin|end|left|right)\b", inner
        ):
            errors.append(f"{where} puts complex mathematics inside inline delimiters")
    outside_parts: list[str] = []
    cursor = 0
    for start, end, _ in spans:
        outside_parts.append(text[cursor:start])
        cursor = end
    outside_parts.append(text[cursor:])
    outside = "".join(outside_parts)
    if re.search(
        r"\\(?:frac|int|sum|prod|sqrt|begin|end|left|right|mathbf|operatorname|lim)\b",
        outside,
    ):
        errors.append(f"{where} contains raw LaTeX outside math delimiters")

def validate_fingerprint(value: Any, where: str, errors: list[str]) -> None:
    if not nonempty(value):
        errors.append(f"{where} must be a non-empty fingerprint")
        return
    text = str(value).strip()
    pattern = (
        r"F1\{机制族=.+?｜最早误判=.+?｜决定性关系=.+?｜缺失动作=.+?｜失分后果=.+?\}"
        r"(?:；F2\{机制族=.+?｜最早误判=.+?｜决定性关系=.+?｜缺失动作=.+?｜失分后果=.+?\})?"
    )
    if not re.fullmatch(pattern, text) or text.count("F1{") != 1 or text.count("F2{") > 1:
        errors.append(f"{where} does not match the canonical fingerprint syntax")
    if "$" in text or "\\" in text:
        errors.append(f"{where} must be plain readable text without LaTeX delimiters or commands")


BUNDLE_PROTOCOL = "kaoyan-math-review-bundle-v3"
MANIFEST_PROTOCOL = "kaoyan-math-write-manifest-v3"
OUTCOMES = {"独立做对", "提示后做对", "蒙对", "做错", "卡住", "证据不足", "未提交"}
A, B, C, D = sorted(MASTERY_LEVELS)
NEW_VALIDATED = "已通过新题验证"
DIAGNOSIS_FIELDS = {"错误类型", "深层错因", "核心诊断", "错因机制指纹"}
MODULES = {"高等数学", "线性代数", "概率论与数理统计"}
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
MODULE_ALIASES = MATH_MODULE_ALIASES
MATH_EXAMS = {"数学一", "数学二", "数学三", "数学"}
EXAM_ALIASES = MATH_EXAM_ALIASES
ROW_FIELDS = {"题目", "题目标识", "模块", "章节", "题号", "来源页", "错误类型", "深层错因", "掌握等级", "重复状态", "高价值题", "首次复盘", "最近复盘", "复盘次数", "核心诊断", "最近报告", "错因机制指纹"}
OPTIONAL_ROW_FIELDS = {"卷种", "题干"}


def normalize_module(value):
    text_val = (value or "").strip()
    return MODULE_ALIASES.get(text_val, text_val)


def normalize_exam(value):
    text_val = (value or "").strip()
    if not text_val:
        return ""
    return EXAM_ALIASES.get(text_val, text_val)


def infer_summary_exam(summary_obj):
    explicit = normalize_exam(summary_obj.get("exam"))
    if explicit:
        need(explicit in MATH_EXAMS, "invalid summary.exam")
        return explicit
    hay = " ".join(summary_obj.get("covered_questions", [])) + " " + str(summary_obj.get("coverage_note", ""))
    hits = [ex for ex in ("数学一", "数学二", "数学三") if ex in hay]
    return hits[0] if len(hits) == 1 else "数学"


def need(condition, message):
    if not condition:
        raise ValidationError([message])


def text(value, name):
    need(nonempty(value), f"{name}: non-empty text required")
    return value


def public(value, name):
    text(value, name)
    errors = []
    validate_visible_purity(value, name, errors)
    validate_math_markdown(value, name, errors)
    need(not errors, "; ".join(errors))
    return value


def strings(value, name):
    need(isinstance(value, list) and all(nonempty(x) for x in value), f"{name}: text list required")
    need(len(value) == len(set(value)), f"{name}: duplicate entries")
    return value


def timestamp(value):
    text(value, "attempt_at")
    need(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)), "attempt_at: use local date YYYY-MM-DD")
    datetime.fromisoformat(value)
    return value


def stable_key(source):
    text(source.get("page_id"), "source.page_id")
    label = " ".join(text(source.get("question_label"), "source.question_label").strip(" #*：:·").split())
    need(bool(label), "empty normalized question label")
    return source["page_id"] + "|" + label


def source_check(source):
    need(isinstance(source, dict), "source must be an object")
    for field in ("page_id", "page_title", "question_label", "url"):
        text(source.get(field), "source." + field)
    ref = source["url"]
    need(not any(ch.isspace() for ch in ref) and not ref.lower().startswith(("javascript:", "data:")), "source URL/path invalid")
    return stable_key(source)


def observation_check(o):
    need(isinstance(o, dict), "observation must be an object")
    timestamp(o.get("attempt_at"))
    need(o.get("outcome") in OUTCOMES, "invalid outcome")
    for field in ("no_hints", "key_steps_complete", "verified"):
        need(type(o.get(field)) is bool, f"observation.{field}: boolean required")
    public(o.get("evidence"), "observation.evidence")
    if o["outcome"] == "独立做对":
        need(all(o[x] for x in ("no_hints", "key_steps_complete", "verified")), "independent pass needs verified complete unaided work")
    if o["outcome"] == "提示后做对":
        need(not o["no_hints"], "hinted pass cannot claim no hints")


def independent(o):
    return o["outcome"] == "独立做对" and all(o[x] for x in ("no_hints", "key_steps_complete", "verified"))


def attempts(q):
    values = {o["attempt_at"]: o for o in q["prior_attempts"]}
    values[q["observation"]["attempt_at"]] = q["observation"]
    return sorted(values.values(), key=lambda o: o["attempt_at"])


def mastery(q):
    observations = attempts(q)
    last = observations[-1]
    if last["outcome"] in {"证据不足", "未提交"}:
        return None
    if (q["history_complete"] and not q["unresolved_causes"] and len(observations) >= 2
            and all(independent(o) for o in observations[-2:])
            and observations[-2]["attempt_at"][:10] != last["attempt_at"][:10]):
        return A
    proposed = q.get("mastery")
    need(proposed in {B, C, D}, "non-A mastery must be evidence-backed B/C/D")
    if last["outcome"] in {"提示后做对", "蒙对"}:
        need(proposed != A, "hint/guess cannot establish A")
    if last["outcome"] == "卡住":
        need(proposed in {C, D}, "stuck attempt cannot claim the main method (B)")
    return proposed


def diagnosis_check(d):
    need(isinstance(d, dict) and set(d) == DIAGNOSIS_FIELDS, "diagnosis requires four existing fields")
    need(d["错误类型"] in ERROR_TYPES, "invalid error type")
    causes = strings(d["深层错因"], "deep causes")
    need(bool(causes) and set(causes) <= DEEP_CAUSES, "invalid deep causes")
    public(d["核心诊断"], "diagnosis")
    errors = []
    validate_fingerprint(d["错因机制指纹"], "fingerprint", errors)
    need(not errors, "; ".join(errors))


def gate(batch):
    need(batch.get("protocol") == BUNDLE_PROTOCOL, "unsupported bundle protocol; rebuild old scratch bundles from source")
    text(batch.get("batch_id"), "batch_id")
    for field in ("questions", "summaries", "transfers"):
        need(isinstance(batch.get(field), list), f"{field}: list required")
    need(any(batch[k] for k in ("questions", "summaries", "transfers")), "empty batch")
    keys = set()
    for q in batch["questions"]:
        key = text(q.get("key"), "question.key")
        need(key not in keys, "duplicate question key")
        keys.add(key)
        for field in ("title", "stem", "feedback", "old_cause_change", "next_action"):
            public(q.get(field), key + "." + field)
        q_mod = normalize_module(q.get("module"))
        need(q_mod in MODULES, f"invalid module: {q.get('module')!r} (expected one of {sorted(MODULES)})")
        if q.get("exam") is not None:
            need(normalize_exam(q.get("exam")) in MATH_EXAMS, "invalid question.exam")
        text(q.get("chapter"), "chapter")
        need(type(q.get("write")) is bool, "question.write must be explicit")
        if q.get("source"):
            source_check(q["source"])
        if q["write"]:
            source_check(q.get("source"))
        observation_check(q.get("observation"))
        need(isinstance(q.get("prior_attempts"), list), "prior_attempts required")
        for old in q["prior_attempts"]:
            observation_check(old)
        dates = [o["attempt_at"] for o in q["prior_attempts"]]
        need(len(dates) == len(set(dates)), "duplicate historical attempts")
        need(type(q.get("history_complete")) is bool, "history_complete required")
        strings(q.get("unresolved_causes"), "unresolved_causes")
        need(q.get("event") in {"new", "correction"}, "event must be new or correction; retry reuses manifest")
        if q["event"] == "new" and dates:
            need(q["observation"]["attempt_at"] > max(dates), "new attempt must follow existing chronology")
        if q.get("remove_deep_dive") is not None:
            need(type(q["remove_deep_dive"]) is bool, "remove_deep_dive boolean required")
            if q["remove_deep_dive"]:
                need(q["event"] == "correction", "remove_deep_dive only allowed on correction")
                need(not q.get("deep_dive"), "cannot specify both deep_dive and remove_deep_dive=true")
        if q.get("deep_dive") is not None:
            public(q["deep_dive"], key + ".deep_dive")
            need(not re.search(r"(?m)^#{1,3} ", q["deep_dive"]), "deep_dive may only use #### or bold subheadings")
        if q.get("diagnosis") is not None:
            diagnosis_check(q["diagnosis"])
            need(q["observation"]["outcome"] in {"做错", "卡住", "蒙对", "提示后做对"}, "do not invent a diagnosis for correct/unknown work")
            need(q.get("diagnosis_confirmed") is True, "diagnosis not confirmed")
        recurrence = q.get("recurrence")
        need(recurrence is None or recurrence in RECURRENCE_STATES - {NEW_VALIDATED}, "transfer state must use explicit transfer evidence")
        if recurrence:
            h = q.get("history", {})
            need(h.get("coverage_complete") is True, "omit recurrence while retrieval incomplete")
            public(h.get("reason"), "history.reason")
            refs = strings(h.get("references"), "history.references")
            if recurrence != "首次出现":
                need(bool(refs), "non-first state needs confirmed historical evidence")
            else:
                need(h.get("potential_matches_resolved") is True, "first requires all consequential candidates resolved")
        if q["write"]:
            need(q["observation"]["outcome"] not in {"证据不足", "未提交"}, "unknown/unsubmitted attempt cannot be persisted as reviewed")
            need(q["observation"]["verified"], "unverified attempt cannot be persisted")
            mastery(q)
    recommended = {}
    for q in batch["questions"]:
        section = (q.get("deep_dive") or "").partition("同因强化题")[2]
        bullets = "\n".join(line for line in section.splitlines() if line.lstrip().startswith("- "))
        refs = {u.split("?")[0] for u in re.findall(r"https?://[^\s\"')\]>]+", bullets)}
        refs.update(t.split("?")[0].strip() for t in re.findall(r"\[[^\]]+\]\(([^)]+)\)", bullets) if t.strip())
        for url in refs:
            need(url not in recommended, f"同因强化题批内重复：{recommended.get(url)} 与 {q['key']} 推荐了同一题")
            recommended[url] = q["key"]
    by_key = {q["key"]: q for q in batch["questions"]}
    for t in batch["transfers"]:
        text(t.get("target_key"), "transfer.target_key")
        timestamp(t.get("verified_at"))
        need(t.get("question_key") in by_key, "transfer source question missing")
        q = by_key[t["question_key"]]
        need(independent(q["observation"]), "transfer requires independent new-question pass")
        source_check(q.get("source"))
        need(stable_key(q["source"]) != t["target_key"], "same question is not transfer")
        tracked = set(strings(t.get("tracked_mechanisms"), "tracked_mechanisms"))
        verified = set(strings(t.get("verified_mechanisms"), "verified_mechanisms"))
        remaining = set(strings(t.get("remaining_mechanisms"), "remaining_mechanisms"))
        need(bool(tracked) and bool(verified) and not verified & remaining and tracked == verified | remaining,
             "transfer must account for every tracked mechanism without overlap")
        need(t.get("target_history_complete") is True, "transfer needs complete target mechanism history")
        timestamp(t.get("target_latest_attempt_at"))
        need(q["observation"]["attempt_at"] >= t["target_latest_attempt_at"], "transfer must follow the target's latest attempt")
        need(t["verified_at"] >= q["observation"]["attempt_at"], "verification cannot predate new-question attempt")
        for field in ("old_evidence", "relation_action", "new_evidence", "feedback"):
            public(t.get(field), "transfer." + field)
    for s in batch["summaries"]:
        text(s.get("page_id"), "summary.page_id")
        need(s.get("kind") in {"paper", "cross_year"}, "invalid summary kind")
        need(s.get("user_designated") is True, "summary page must be user-designated")
        public(s.get("body"), "summary.body")
        sources = strings(s.get("source_refs"), "summary.source_refs")
        need(bool(sources), "summary requires source links")
        covered = set(strings(s.get("covered_questions"), "covered_questions"))
        submitted = set(strings(s.get("submitted_questions"), "submitted_questions"))
        personal = set(strings(s.get("personal_questions"), "personal_questions"))
        need(bool(covered) and personal <= submitted <= covered, "personal findings need submitted covered questions")
        need(type(s.get("complete_paper")) is bool, "complete_paper boolean required")
        if s["complete_paper"]:
            expected = set(strings(s.get("expected_questions"), "expected_questions"))
            need(s.get("inventory_verified") is True and covered == expected, "full-paper claim requires exact verified inventory")
        if s.get("exact_score") is not None:
            public(s.get("scoring_basis"), "scoring_basis")
        public(s.get("coverage_note"), "coverage_note")
    return {"status": "READY", "questions": len(keys), "summaries": len(batch["summaries"]), "transfers": len(batch["transfers"])}


def history_entry(q):
    o = q["observation"]
    heading = "### 作答记录｜" + o["attempt_at"]
    # Use single newlines between entry lines so readback comparison stays stable.
    lines = [heading, "- 本次结果：" + o["outcome"], "- 作答依据：" + o["evidence"],
        "- 核对结论：" + q["feedback"], "- 旧因变化：" + q["old_cause_change"], "- 纠正动作：" + q["next_action"]]
    if q.get("diagnosis"):
        lines.append("- 本次诊断：" + q["diagnosis"]["核心诊断"])
    return "\n".join(lines)


def replace_entry(body, new, old, label):
    need(isinstance(body, str) and isinstance(old, str), "body/old_entry must be exact fetched text")
    heading = new.splitlines()[0]
    if old:
        need(body.count(old) == 1 and old.splitlines()[0] == heading, f"{label}: ambiguous managed entry")
        need(body.count(heading) == 1, f"{label}: duplicate managed headings")
        start = body.index(old)
        tail = body[start:]
        level = len(heading.split(" ", 1)[0])
        boundary = re.search(r"(?m)^#{1," + str(level) + r"} ", tail[len(heading):])
        section = tail if boundary is None else tail[:len(heading) + boundary.start()]
        need(section.rstrip() == old.rstrip(), f"{label}: old_entry must be complete owned section")
        return body.replace(old, new, 1)
    need(heading not in body, f"{label}: existing attempt/section must be fetched before retry")
    return body + ("\n" if body else "") + new


def snapshot_check(s):
    need(isinstance(s, dict), "snapshot must be an object")
    for field in ("page_id", "title", "url", "parent_id"):
        text(s.get(field), "snapshot." + field)
    need(isinstance(s.get("properties"), dict) and isinstance(s.get("body"), str), "snapshot requires complete properties and body")


def _extract_deep_dive(entry_text):
    if not isinstance(entry_text, str):
        return None
    m = re.search(r"(?m)^\*\*深讲\*\*\s*\n", entry_text)
    return entry_text[m.end():] if m else None


def build_manifest(batch, live):
    gate(batch)
    text(live.get("schema_signature"), "schema_signature")
    need(isinstance(live.get("rows"), dict) and isinstance(live.get("pages"), dict), "live rows/pages required")
    readonly = set(strings(live.get("readonly_page_ids"), "readonly_page_ids"))
    operations = []
    used = set()
    rows_changed = set()

    def add(key, kind, old, expected, entry, property_patch, match_key=None, removed_deep_dive=None):
        if old is not None:
            snapshot_check(old)
        token = old["page_id"] if old else "new:" + key
        need(token not in used and token not in readonly, "duplicate or readonly mutation target: " + token)
        used.add(token)
        need(set(property_patch) <= (ROW_FIELDS | OPTIONAL_ROW_FIELDS), "unapproved database field")
        op_obj = {"key": key, "kind": kind, "page_id": old["page_id"] if old else None,
            "stable_key": match_key, "before": old, "expected": expected, "property_patch": property_patch,
            "entry": entry, "before_hash": sha256_json(old), "expected_hash": sha256_json(expected)}
        if removed_deep_dive is not None:
            op_obj["removed_deep_dive"] = removed_deep_dive
        operations.append(op_obj)

    def row(key):
        matches = live["rows"].get(key)
        need(isinstance(matches, list), "exact-key query missing: " + key)
        need(len(matches) <= 1, "duplicate stable key: " + key)
        if matches:
            snapshot_check(matches[0])
            need(ROW_FIELDS <= set(matches[0]["properties"]), "incomplete property snapshot; fetch full row")
            need(matches[0]["properties"].get("题目标识") == key, "snapshot stable key mismatch")
        return copy.deepcopy(matches[0]) if matches else None

    for q in batch["questions"]:
        if not q["write"]:
            continue
        key = stable_key(q["source"])
        old = row(key)
        o = q["observation"]
        old_entry = q.get("old_entry", "")
        current_exists = o["attempt_at"] in {v["attempt_at"] for v in q["prior_attempts"]}
        if q["event"] == "correction":
            need(old is not None and bool(old_entry) and current_exists, "correction requires original attempt and exact owned entry")
        else:
            need(not old_entry and not current_exists, "new attempt must not duplicate existing attempt")
        if old is None:
            need(o["outcome"] in {"做错", "蒙对", "卡住", "提示后做对"} and q.get("diagnosis"), "ordinary correct new question must not enter mistake DB")
            need(q["event"] == "new", "cannot correct nonexistent row")
            need(bool(q.get("deep_dive")), "new mistake row requires deep_dive")
            text(live.get("database_page_id"), "database_page_id")
        entry = history_entry(q)
        props = copy.deepcopy(old["properties"]) if old else copy.deepcopy(live.get("new_row_defaults", {}))
        patch = {}
        if old is None:
            q_exam = normalize_exam(q.get("exam") or batch.get("exam")) or "数学"
            patch.update({"题目": q["title"], "题目标识": key, "卷种": q_exam, "模块": normalize_module(q["module"]), "章节": q["chapter"],
                "题号": q["source"]["question_label"], "来源页": q["source"]["url"], "题干": q["stem"], "高价值题": False,
                "首次复盘": o["attempt_at"][:10], "最近报告": None, "重复状态": None})
        else:
            explicit_exams = {"数学一", "数学二", "数学三"}
            old_exam = normalize_exam(old["properties"].get("卷种"))
            new_exam = normalize_exam(q.get("exam") or batch.get("exam"))
            if old_exam in explicit_exams and new_exam in explicit_exams and old_exam != new_exam:
                need(
                    False,
                    f"卷种冲突：{key} 已有记录属于 {old_exam}，当前提交为 {new_exam}；"
                    "禁止合并跨卷同号题，请为不同卷种区分 source.page_id 或题号",
                )
            if old_exam in explicit_exams and new_exam == "数学":
                need(False, f"卷种不明：{key} 已有记录属于 {old_exam}，请传入一致的 exam 或省略 exam")
            old_cnt = old["properties"].get("复盘次数", 0)
            if q["event"] == "new" and isinstance(old_cnt, int) and old_cnt > 0 and not q["prior_attempts"]:
                need(
                    False,
                    f"疑似撞键或漏传历史：{key} 本地已有 {old_cnt} 次复盘记录，但本次 prior_attempts 为空；"
                    "若为新题请区分 source.page_id/题号，若为二刷请补齐 prior_attempts",
                )
            if old_exam not in explicit_exams and new_exam in explicit_exams and q["event"] == "new":
                old_stem = (old["properties"].get("题干") or "").strip()
                if old_stem and "".join(old_stem.split()) != "".join(q["stem"].split()):
                    need(
                        False,
                        f"旧记录卷种不明且题干不一致（{key}），请先核对旧记录卷种或区分 source.page_id",
                    )
            if new_exam:
                patch["卷种"] = new_exam
            if q.get("stem"):
                patch["题干"] = q["stem"]
        count = props.get("复盘次数", 0)
        need(type(count) is int and count >= 0, "invalid old review count")
        patch["复盘次数"] = count + (q["event"] == "new")
        if q["event"] == "new":
            need(not old or o["attempt_at"][:10] >= props["最近复盘"], "backdated attempt requires explicit historical correction")
            patch["最近复盘"] = o["attempt_at"][:10]
        proposed = mastery(q)
        if proposed:
            patch["掌握等级"] = proposed
        latest = attempts(q)[-1]["attempt_at"] == o["attempt_at"]
        if q.get("diagnosis") and latest:
            patch.update(q["diagnosis"])
            if old and old["properties"].get("核心诊断") != q["diagnosis"]["核心诊断"]:
                entry += "\n- 历史原诊断（保留）：" + str(old["properties"].get("核心诊断", "无"))
        removed_dd = None
        if q["event"] == "correction":
            existing_dd = _extract_deep_dive(old_entry)
            if q.get("remove_deep_dive") is True:
                need(existing_dd is not None, "remove_deep_dive requires existing deep_dive in old_entry")
                removed_dd = existing_dd
            elif q.get("deep_dive"):
                entry += "\n**深讲**\n" + q["deep_dive"]
            elif existing_dd is not None:
                entry += "\n**深讲**\n" + existing_dd
        elif q.get("deep_dive"):
            entry += "\n**深讲**\n" + q["deep_dive"]
        if q.get("recurrence"):
            patch["重复状态"] = q["recurrence"]
        if q.get("summary_page_id"):
            summary_id = q["summary_page_id"]
            need(any(s["page_id"] == summary_id for s in batch["summaries"]), "linked summary must be in confirmed batch")
            summary_snapshot = live["pages"].get(summary_id)
            snapshot_check(summary_snapshot)
            patch["最近报告"] = summary_snapshot["url"]
        if old and props.get("掌握等级") == A and q["event"] == "new" and independent(o) and not q["unresolved_causes"]:
            patch["掌握等级"] = A
        last_observation = attempts(q)[-1]
        if old and props.get("重复状态") == NEW_VALIDATED and independent(last_observation) and not q["unresolved_causes"]:
            patch["重复状态"] = NEW_VALIDATED
        if old and props.get("重复状态") == NEW_VALIDATED and not independent(last_observation):
            need(q.get("recurrence") is not None, "prior transfer state cannot survive failure without reassessment")
        props.update(patch)
        body = replace_entry(old["body"] if old else "", entry, old_entry, key)
        expected = {**old, "properties": props, "body": body} if old else {
            "page_id": None, "url": None, "title": q["title"], "parent_id": live["database_page_id"], "properties": props, "body": body}
        add(key, "row", old, expected, entry, patch, key, removed_deep_dive=removed_dd)
        rows_changed.add(key)

    by_key = {q["key"]: q for q in batch["questions"]}
    for t in batch["transfers"]:
        key = t["target_key"]
        old = row(key)
        need(old is not None, "transfer target must already exist")
        need(t["target_latest_attempt_at"][:10] >= old["properties"]["最近复盘"], "transfer target history is stale")
        q = by_key[t["question_key"]]
        src = q["source"]
        heading = "### 新题验证｜" + t["verified_at"] + "｜" + src["page_title"] + " " + src["question_label"]
        entry = heading + "\n" + t["feedback"] + "\n" + f"[《{src['page_title']}》{src['question_label']}]({src['url']})"
        public(entry, "transfer.entry")
        patch = {} if t["remaining_mechanisms"] else {"重复状态": NEW_VALIDATED, "掌握等级": A}
        existing = next((op for op in operations if op["stable_key"] == key), None)
        expected = copy.deepcopy(existing["expected"] if existing else old)
        if t["remaining_mechanisms"]:
            need(expected["properties"].get("掌握等级") != A and expected["properties"].get("重复状态") != NEW_VALIDATED,
                 "remaining mechanisms conflict with old promotion; explicitly reassess target first")
        if existing and existing["kind"] == "row":
            current = next(v for v in batch["questions"] if v["write"] and stable_key(v["source"]) == key)
            need(t["target_latest_attempt_at"] >= attempts(current)[-1]["attempt_at"], "merged transfer must include latest current attempt")
            need(not patch or not current["unresolved_causes"], "current unresolved causes prevent transfer promotion")
        expected["properties"].update(patch)
        expected["body"] = replace_entry(expected["body"], entry, t.get("old_entry", ""), key)
        if existing:
            existing["expected"] = expected
            existing["expected_hash"] = sha256_json(expected)
            existing["property_patch"].update(patch)
            existing["entry"] += "\n\n" + entry
        else:
            add(key, "transfer", old, expected, entry, patch, key)

    for s in batch["summaries"]:
        old = copy.deepcopy(live["pages"].get(s["page_id"]))
        snapshot_check(old)
        need(old["page_id"] == s["page_id"], "summary target mismatch")
        exam_label = infer_summary_exam(s)
        heading = f"## {exam_label}真题归纳" if s["kind"] == "paper" else f"## {exam_label}跨年归纳"
        entry = heading + "\n" + s["coverage_note"] + "\n" + s["body"]
        need(not re.search(r"(?m)^#{1,2} ", s["body"]), "summary body cannot introduce peer/parent headings")
        expected = copy.deepcopy(old)
        expected["body"] = replace_entry(old["body"], entry, s.get("old_entry", ""), s["page_id"])
        add(s["page_id"], "summary", old, expected, entry, {})
    need(bool(operations), "no writable targets; deliver chat feedback instead")
    manifest = {"protocol": MANIFEST_PROTOCOL, "batch_id": batch["batch_id"], "bundle_hash": sha256_json(batch),
        "schema_signature": live["schema_signature"], "operations": operations,
        "allowlist": sorted(used), "readonly_page_ids": sorted(readonly)}
    manifest["manifest_hash"] = sha256_json(manifest)
    return manifest


def manifest_check(manifest):
    need(manifest.get("protocol") == MANIFEST_PROTOCOL, "unsupported manifest protocol")
    content = {k: v for k, v in manifest.items() if k != "manifest_hash"}
    need(manifest.get("manifest_hash") == sha256_json(content), "manifest changed after preparation")


def preview(manifest):
    manifest_check(manifest)
    lines = ["本批拟保存：", ""]
    for op in manifest["operations"]:
        old = op["before"]
        label = op["expected"]["title"]
        if old:
            label = f"[{label}]({old['url']})"
        kind = {"row": "作答记录", "transfer": "关联旧题验证", "summary": "真题归纳"}[op["kind"]]
        lines.append(f"- {'新建错题记录' if old is None else '更新'}：{label}（{kind}）")
        for name, value in op["property_patch"].items():
            if name in {"题目标识", "错因机制指纹"}:
                continue
            previous = old["properties"].get(name) if old else None
            if previous != value:
                def display(v):
                    if v is None:
                        return "空"
                    if isinstance(v, list):
                        return "、".join(v)
                    if type(v) is bool:
                        return "是" if v else "否"
                    return str(v)
                lines.append(f"  - {name}：{display(previous)} → {display(value)}")
        if op.get("removed_deep_dive"):
            removed_txt = str(op["removed_deep_dive"])
            preview_lines = removed_txt.splitlines()[:3]
            summary_tail = " / ".join(ln.strip() for ln in preview_lines if ln.strip())
            lines.append(f"  - 深讲：【将删除既有深讲段，请确认】（原长 {len(removed_txt)} 字：{summary_tail}）")
        lines.extend(["", op["entry"], ""])
    return "\n".join(lines)


def reconcile(manifest, actual):
    manifest_check(manifest)
    need(actual.get("schema_signature") == manifest["schema_signature"], "schema drift")
    need(isinstance(actual.get("targets"), dict), "actual.targets required")
    retry, conflicts, states = [], [], []
    for op in manifest["operations"]:
        key = op["key"]
        matches = actual["targets"].get(key)
        need(isinstance(matches, list), "missing readback query: " + key)
        state = "conflict"
        if len(matches) <= 1:
            found = copy.deepcopy(matches[0]) if matches else None
            if found:
                snapshot_check(found)
            if op["before"] is None and found:
                # Creation IDs are assigned by the store. Bind only after exact-key query and full content match.
                if found["properties"].get("题目标识") == op["stable_key"]:
                    found["page_id"] = None
                    found["url"] = None
            if sha256_json(found) == op["expected_hash"]:
                state = "expected"
            elif sha256_json(found) == op["before_hash"]:
                state = "old"
        states.append({"key": key, "state": state})
        if state == "old":
            retry.append(key)
        elif state == "conflict":
            conflicts.append(key)
    allowed_ids = {o["page_id"] for o in manifest["operations"] if o["page_id"]}
    created_ids = {s[0]["page_id"] for o in manifest["operations"] if o["before"] is None
                   and (s := actual["targets"].get(o["key"])) and len(s) == 1}
    touched = set(strings(actual.get("mutation_page_ids"), "mutation_page_ids"))
    need(touched <= allowed_ids | created_ids and not touched & set(manifest["readonly_page_ids"]), "mutation log exceeds allowlist")
    return {"states": states, "retry": retry, "conflicts": conflicts, "mismatch_count": len(retry) + len(conflicts)}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("gate", "validate"):
        sub.add_parser(command).add_argument("bundle")
    prepare = sub.add_parser("manifest")
    prepare.add_argument("--bundle", required=True)
    prepare.add_argument("--live", required=True)
    prepare.add_argument("--output", required=True)
    show = sub.add_parser("preview")
    show.add_argument("--manifest", required=True)
    show.add_argument("--output")
    check = sub.add_parser("reconcile")
    check.add_argument("--manifest", required=True)
    check.add_argument("--actual", required=True)
    check.add_argument("--output")
    sub.add_parser("self-test")
    args = parser.parse_args(argv)
    try:
        if args.command in {"gate", "validate"}:
            result = gate(load_json(args.bundle))
        elif args.command == "manifest":
            result = build_manifest(load_json(args.bundle), load_json(args.live))
        elif args.command == "preview":
            result = preview(load_json(args.manifest))
        elif args.command == "reconcile":
            result = reconcile(load_json(args.manifest), load_json(args.actual))
        else:
            from test_review_bundle import run
            result = run()
        output = getattr(args, "output", None)
        if output:
            if isinstance(result, str):
                Path(output).write_text(result + "\n", encoding="utf-8", newline="\n")
            else:
                dump_json(output, result)
            print("READY " + args.command)
        else:
            print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if isinstance(result, dict) and result.get("mismatch_count", 0) else 0
    except (ValidationError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(json.dumps({"status": "BLOCKED", "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
