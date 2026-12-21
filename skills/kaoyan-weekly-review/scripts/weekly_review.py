#!/usr/bin/env python3
"""Pure-local, pluggable-subject weekly review generator and validator.

Stdlib only. Zero Notion dependencies. Zero hardcoded personal paths.
Reads local stores produced by:
  - kaoyan-math-review  (记录快照.json or 数学*.csv + 正文/错题/*.md)
  - kaoyan-vocab        (vocab.csv)
  - kaoyan-reading      (errors.csv + attempts.csv)
  - kaoyan-politics     (questions.csv)
  - kaoyan-major-recite (recite-store.json)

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

CN_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")

DEFAULT_QUOTAS = {
    "math_calculus": 5,
    "math_linear_algebra": 5,
    "vocab": 20,
    "reading_passages": 1,
    "politics": 10,
    "major": 1,
}
DEFAULT_ENABLED = ["math", "vocab", "reading", "politics", "major"]

ANSWER_DIVIDER = "## 参考答案与历史诊断（作答后再核对）"
SPOILER_MARKERS = re.compile(
    r"(?:参考答案|标准答案|正确答案|核心诊断|一句话教训|错因机制指纹|我的答案|错误类型|深层错因)\s*[：:]"
)
STRIP_HEADING_RE = re.compile(
    r"答案|解析|解答|诊断|错因|教训|思路|卡点|作答|复盘记录|掌握|指纹|总结"
)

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


def today_cn(now_arg: str | None) -> date:
    if now_arg:
        raw = now_arg.strip()
        return date.fromisoformat(raw[:10])
    return datetime.now(CN_TZ).date()


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def body_name(ident: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", ident.replace("\\|", "|").replace("|", "~")).strip() + ".md"


def strip_math_spoilers(md_text: str) -> str:
    """Keep only stem/non-spoiler lines from a local math mistake body file."""
    out: list[str] = []
    skipping = False
    for line in md_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            if STRIP_HEADING_RE.search(title):
                skipping = True
                continue
            skipping = False
        if skipping:
            continue
        if SPOILER_MARKERS.search(stripped):
            continue
        out.append(line)
    return "\n".join(out).strip()


def resolve_config(args: argparse.Namespace) -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    cfg_base = Path.cwd()
    if getattr(args, "config", None):
        cfg_path = Path(args.config).resolve()
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        cfg_base = cfg_path.parent

    def resolve_path(raw: str | None) -> Path | None:
        if not raw:
            return None
        p = Path(raw).expanduser()
        return p if p.is_absolute() else (cfg_base / p).resolve()

    paths_cfg = cfg.get("paths") or {}
    weekly_cfg = cfg.get("weekly_review") or {}

    enabled_raw = cfg.get("enabled_subjects")
    enabled = set(enabled_raw) if isinstance(enabled_raw, list) and enabled_raw else set(DEFAULT_ENABLED)

    quotas = dict(DEFAULT_QUOTAS)
    if isinstance(weekly_cfg.get("quotas"), dict):
        quotas.update({k: int(v) for k, v in weekly_cfg["quotas"].items()})
    if getattr(args, "quotas", None):
        quotas.update({k: int(v) for k, v in json.loads(args.quotas).items()})

    cooldown_days = args.cooldown_days if getattr(args, "cooldown_days", None) is not None else int(weekly_cfg.get("cooldown_days", 14))

    def pick(cli_val: str | None, env_key: str, cfg_key: str) -> Path | None:
        if cli_val:
            return Path(cli_val).expanduser().resolve()
        if os.environ.get(env_key):
            return Path(os.environ[env_key]).expanduser().resolve()
        return resolve_path(paths_cfg.get(cfg_key))

    major_store = pick(getattr(args, "major_store", None), "KAOYAN_MAJOR_DATA_DIR", "major_store")
    if major_store and major_store.is_dir():
        major_store = major_store / "recite-store.json"

    output_dir = getattr(args, "output_dir", None)
    out_resolved = Path(output_dir).expanduser().resolve() if output_dir else (resolve_path(paths_cfg.get("weekly_output_dir")) or (Path.cwd() / "weekly-reviews"))

    return {
        "enabled": enabled,
        "quotas": quotas,
        "cooldown_days": max(0, cooldown_days),
        "output_dir": out_resolved,
        "stores": {
            "math": pick(getattr(args, "math_dir", None), "KAOYAN_MATH_DATA_DIR", "math_dir"),
            "vocab": pick(getattr(args, "vocab_dir", None), "KAOYAN_VOCAB_DATA_DIR", "vocab_dir"),
            "reading": pick(getattr(args, "reading_dir", None), "KAOYAN_READING_DATA_DIR", "reading_dir"),
            "politics": pick(getattr(args, "politics_dir", None), "KAOYAN_POLITICS_DATA_DIR", "politics_dir"),
            "major": major_store,
        },
    }


def load_cooldown_ids(output_dir: Path, ref_date: date, cooldown_days: int) -> set[str]:
    ids: set[str] = set()
    if cooldown_days <= 0 or not output_dir.is_dir():
        return ids
    cutoff = ref_date - timedelta(days=cooldown_days)
    for mp in sorted(output_dir.glob("manifest-*.json")):
        try:
            data = json.loads(mp.read_text(encoding="utf-8-sig"))
            gen_date = date.fromisoformat(str(data.get("generated_date", ""))[:10])
        except (OSError, json.JSONDecodeError, ValueError):
            continue
        if cutoff <= gen_date <= ref_date:
            for item in data.get("selected_ids", []):
                ids.add(str(item))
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
    items: list[dict[str, Any]] = []
    for r in rows:
        ident = clean(r.get("题目标识")).replace("\\|", "|") or clean(r.get("url"))
        if not ident:
            continue
        module = clean(r.get("模块"))
        branch = "math_linear_algebra" if "线" in module else "math_calculus"
        mastery = clean(r.get("掌握等级"))
        if mastery == "A｜稳定掌握":
            continue
        recur = clean(r.get("重复状态"))
        body_path = store_dir / "正文" / "错题" / body_name(ident)
        prompt_text = ""
        if body_path.is_file():
            prompt_text = strip_math_spoilers(body_path.read_text(encoding="utf-8-sig"))
        if not prompt_text:
            prompt_text = f"重做原题：{clean(r.get('题目')) or clean(r.get('题号')) or ident}（请对照本地错题来源页）。"
        items.append({
            "uid": f"math:{ident}",
            "subject": branch,
            "title": clean(r.get("题目")) or clean(r.get("题号")) or ident,
            "chapter": clean(r.get("章节")) or module,
            "prompt": prompt_text,
            "answer_note": f"掌握等级：{mastery or '未标'}；历史诊断：{clean(r.get('核心诊断')) or '见本地错题正文'}；错误类型：{clean(r.get('错误类型')) or '未标'}。",
            "source_ref": str(body_path.name) if body_path.is_file() else clean(r.get("来源页")),
            "sort_key": (0 if recur == "仍在重复" else 1, MASTERY_RANK.get(mastery, 3), clean(r.get("date:最近复盘:start")) or "0000-00-00", ident),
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
    grouped: dict[tuple[str, str, str, str], list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        key = (clean(r.get("year")), clean(r.get("module")), clean(r.get("unit")), clean(r.get("variant")))
        grouped[key].append(r)
    items: list[dict[str, Any]] = []
    for key, grp in grouped.items():
        year, module, unit, variant = key
        label = f"{year} {module} {unit}" + (f"（{variant}）" if variant else "")
        unresolved = sum(1 for g in grp if clean(g.get("redo_status")) in {"未重做", "重做仍错"})
        qnums = ", ".join(clean(g.get("item")) for g in grp)
        lessons = "；".join(f"第{clean(g.get('item'))}题：{clean(g.get('lesson'))}" for g in grp if clean(g.get("lesson")))
        last_date = max((clean(g.get("date")) for g in grp), default="0000-00-00")
        uid = f"reading:{'|'.join(key)}"
        items.append({
            "uid": uid,
            "subject": "reading_passages",
            "title": label,
            "prompt": f"限时重练 **{label}**（重点关注题号：{qnums}，请对照个人真题原卷作答）。",
            "answer_note": f"{label}｜待复盘 {unresolved}/{len(grp)} 题｜历史要点：{lessons or '见 errors.csv'}",
            "source_ref": clean(grp[0].get("review_page")),
            "sort_key": (0 if unresolved > 0 else 1, -unresolved, last_date, uid),
        })
    return ("ok", items) if items else ("empty", [])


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
        items.append({
            "uid": f"major:{qid}",
            "subject": "major",
            "title": clean(q.get("title")) or qid,
            "prompt": f"**{clean(q.get('title')) or qid}**（{clean(q.get('chapter'))}｜{clean(q.get('kind'))}）\n\n{clean(q.get('question'))}",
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
        inventory[name] = {"status": status, "count": len(items), "items": items}
    return inventory


def make_plan(cfg: dict[str, Any], ref_date: date) -> dict[str, Any]:
    inventory = collect_inventory(cfg, ref_date)
    cooldown = load_cooldown_ids(cfg["output_dir"], ref_date, cfg["cooldown_days"])
    quotas = cfg["quotas"]

    by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for mod in ("math", "vocab", "reading", "politics", "major"):
        for item in inventory[mod]["items"]:
            by_bucket[item["subject"]].append(item)

    sections: dict[str, list[dict[str, Any]]] = {}
    selected_ids: list[str] = []
    skipped_cooldown = 0
    for bucket in ("math_calculus", "math_linear_algebra", "vocab", "reading_passages", "politics", "major"):
        q_limit = max(0, int(quotas.get(bucket, 0)))
        candidates = sorted(by_bucket.get(bucket, []), key=lambda x: x["sort_key"])
        fresh = [c for c in candidates if c["uid"] not in cooldown]
        skipped_cooldown += len(candidates) - len(fresh)
        chosen = fresh[:q_limit]
        sections[bucket] = [{k: v for k, v in c.items() if k != "sort_key"} for c in chosen]
        selected_ids.extend(c["uid"] for c in chosen)

    return {
        "schema": "kaoyan-weekly-review-v2",
        "generated_date": ref_date.isoformat(),
        "cooldown_days": cfg["cooldown_days"],
        "skipped_in_cooldown": skipped_cooldown,
        "status_by_module": {k: {"status": v["status"], "available": v["count"]} for k, v in inventory.items()},
        "quotas": quotas,
        "sections": sections,
        "selected_ids": selected_ids,
        "total_selected": len(selected_ids),
    }


BUCKET_LABELS = [
    ("math_calculus", "一、高等数学"),
    ("math_linear_algebra", "二、线性代数"),
    ("vocab", "三、英语难词（英译汉辨认）"),
    ("reading_passages", "四、英语阅读 / 完形 / 新题型 / 翻译"),
    ("politics", "五、政治选择题"),
    ("major", "六、专业课主观题 / 背诵抽查"),
]


def render_page(plan: dict[str, Any]) -> str:
    lines = [
        f"# 考研周复盘练习（{plan['generated_date']}）",
        "",
        f"> 本页共选出 {plan['total_selected']} 项，冷却窗口 {plan['cooldown_days']} 天（已跳过冷却期内 {plan['skipped_in_cooldown']} 项）。作答前请勿翻至文末答案区。",
        "",
    ]
    for bucket, heading in BUCKET_LABELS:
        items = plan["sections"].get(bucket, [])
        if not items:
            continue
        lines.append(f"## {heading}（{len(items)} 项）")
        lines.append("")
        for idx, item in enumerate(items, 1):
            lines.append(f"### {idx}. {item['title']}")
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
    for bucket, heading in BUCKET_LABELS:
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
    errs: list[str] = []
    if ANSWER_DIVIDER not in page_text:
        errs.append(f"缺少答案分隔标题：{ANSWER_DIVIDER}")
        return errs
    question_part, _, _ = page_text.partition(ANSWER_DIVIDER)
    for m in SPOILER_MARKERS.finditer(question_part):
        errs.append(f"题面区泄露答案/诊断字段：{m.group(0)}")
    expected_total = sum(len(v) for v in manifest.get("sections", {}).values())
    if expected_total != manifest.get("total_selected"):
        errs.append("manifest selected 总数与各模块之和不一致")
    if len(manifest.get("selected_ids", [])) != len(set(manifest.get("selected_ids", []))):
        errs.append("manifest selected_ids 存在重复")
    for bucket, _ in BUCKET_LABELS:
        for item in manifest.get("sections", {}).get(bucket, []):
            if item["title"] not in question_part:
                errs.append(f"题面区缺失条目：{item['title']}")
    return errs


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")


def run_self_test() -> int:
    base = Path(os.environ.get("KAOYAN_WEEKLY_REVIEW_TEST_ROOT") or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as td:
        root = Path(td)
        # 1. Synthetic Math store (2 calculus, 1 linear algebra, 1 mastered A)
        math_dir = root / "math"
        (math_dir / "正文" / "错题").mkdir(parents=True)
        (math_dir / "正文" / "错题" / "2024~第1题.md").write_text(
            "### 原题\n\n计算极限 $\\lim_{x\\to 0} \\frac{\\sin x}{x}$。\n\n### 核心诊断\n\n不能提前看到这句。\n",
            encoding="utf-8",
        )
        snap = {
            "tables": [{
                "name": "数学错题复盘记录",
                "rows": [
                    {"题目": "高数极限题", "题号": "1", "题目标识": "2024|第1题", "模块": "高等数学", "章节": "极限", "错误类型": "计算错误", "核心诊断": "漏负号", "掌握等级": "C｜被动理解", "重复状态": "仍在重复", "date:最近复盘:start": "2026-10-01"},
                    {"题目": "高数积分题", "题号": "2", "题目标识": "2024|第2题", "模块": "高等数学", "章节": "积分", "错误类型": "思路缺失", "核心诊断": "未换元", "掌握等级": "D｜结构缺失", "重复状态": "首次出现", "date:最近复盘:start": "2026-10-02"},
                    {"题目": "线代特征值题", "题号": "3", "题目标识": "2024|第3题", "模块": "线性代数", "章节": "特征值", "错误类型": "条件遗漏", "核心诊断": "忘记对称性", "掌握等级": "B｜基本掌握但不稳定", "重复状态": "仍在重复", "date:最近复盘:start": "2026-10-03"},
                    {"题目": "已掌握题", "题号": "4", "题目标识": "2024|第4题", "模块": "高等数学", "章节": "导数", "错误类型": "", "核心诊断": "", "掌握等级": "A｜稳定掌握", "重复状态": "", "date:最近复盘:start": "2026-10-04"},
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

        # 3. Synthetic Reading store
        reading_dir = root / "reading"
        reading_dir.mkdir()
        (reading_dir / "errors.csv").write_text(
            "attempt_id,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group\n"
            "a1,2024,阅读,Text 1,,21,例证题,推理,表层冒充论点,做错,看错段,先找论点句,2026-10-01,未重做,reviews/2024-t1.md,\n",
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
        cfg_file = root / "workspace.json"
        write_json(cfg_file, {
            "enabled_subjects": ["math", "vocab", "reading", "politics", "major"],
            "paths": {
                "math_dir": str(math_dir),
                "vocab_dir": str(vocab_dir),
                "reading_dir": str(reading_dir),
                "politics_dir": str(root / "politics"),
                "major_store": str(major_path),
                "weekly_output_dir": str(out_dir),
            },
        })

        ns = argparse.Namespace(config=str(cfg_file), math_dir=None, vocab_dir=None, reading_dir=None, politics_dir=None, major_store=None, output_dir=str(out_dir), quotas=None, cooldown_days=14)
        cfg = resolve_config(ns)
        plan1 = make_plan(cfg, date(2026, 10, 5))
        assert plan1["total_selected"] == 8, plan1
        assert "math:2024|第4题" not in plan1["selected_ids"]
        assert "major:ITEM-2" not in plan1["selected_ids"]

        page1 = render_page(plan1)
        assert "不能提前看到这句" not in page1.partition(ANSWER_DIVIDER)[0]
        assert "obscure" in page1.partition(ANSWER_DIVIDER)[0]
        errs = validate_pair(plan1, page1)
        assert not errs, errs

        write_json(out_dir / "manifest-2026-10-05.json", plan1)
        (out_dir / "weekly-review-2026-10-05.md").write_text(page1, encoding="utf-8", newline="")

        # Cooldown check: 3 days later all 8 should be skipped
        plan2 = make_plan(cfg, date(2026, 10, 8))
        assert plan2["total_selected"] == 0 and plan2["skipped_in_cooldown"] == 8, plan2

        # Partial-subject mode: only math + vocab configured, missing others shouldn't crash
        partial_cfg = resolve_config(argparse.Namespace(config=None, math_dir=str(math_dir), vocab_dir=str(vocab_dir), reading_dir=None, politics_dir=None, major_store=None, output_dir=str(root / "out2"), quotas='{"math_calculus":1,"vocab":1}', cooldown_days=14))
        plan3 = make_plan(partial_cfg, date(2026, 10, 5))
        assert plan3["total_selected"] == 3, plan3  # 1 calculus + 1 linear algebra + 1 vocab
        assert plan3["status_by_module"]["reading"]["status"] == "unavailable"
        assert plan3["status_by_module"]["politics"]["status"] == "unavailable"
        assert plan3["status_by_module"]["major"]["status"] == "unavailable"

    print("PASS: kaoyan-weekly-review self-test (5-subject plan/build/validate, spoiler isolation, 14-day cooldown, partial-subject mode)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Pure-local pluggable-subject Kaoyan weekly review generator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", help="workspace.json 路径")
        p.add_argument("--math-dir")
        p.add_argument("--vocab-dir")
        p.add_argument("--reading-dir")
        p.add_argument("--politics-dir")
        p.add_argument("--major-store")
        p.add_argument("--output-dir")
        p.add_argument("--quotas", help="JSON 字符串覆盖各模块抽题数量")
        p.add_argument("--cooldown-days", type=int)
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
    ref_date = today_cn(args.now)
    if args.cmd == "inspect-local":
        inv = collect_inventory(cfg, ref_date)
        summary = {k: {"status": v["status"], "count": v["count"]} for k, v in inv.items()}
        if args.format == "json":
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            for k, info in summary.items():
                print(f"{k:10s} | {info['status']:11s} | {info['count']} 项候选")
        return 0
    if args.cmd == "plan":
        plan = make_plan(cfg, ref_date)
        text = json.dumps(plan, ensure_ascii=False, indent=2) if args.format == "json" else "\n".join(
            f"{bucket}: {len(plan['sections'].get(bucket, []))} 项" for bucket, _ in BUCKET_LABELS
        )
        if args.output:
            Path(args.output).write_text(text + "\n", encoding="utf-8", newline="")
        print(text)
        return 0
    if args.cmd == "build":
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig")) if args.plan else make_plan(cfg, ref_date)
        page_text = render_page(plan)
        errs = validate_pair(plan, page_text)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        out_dir = cfg["output_dir"]
        out_dir.mkdir(parents=True, exist_ok=True)
        day_str = plan["generated_date"]
        page_path = out_dir / f"weekly-review-{day_str}.md"
        manifest_path = out_dir / f"manifest-{day_str}.json"
        if page_path.exists() or manifest_path.exists():
            stamp = datetime.now(CN_TZ).strftime("%H%M%S")
            page_path = out_dir / f"weekly-review-{day_str}-{stamp}.md"
            manifest_path = out_dir / f"manifest-{day_str}-{stamp}.json"
        page_path.write_text(page_text, encoding="utf-8", newline="")
        write_json(manifest_path, plan)
        print(f"BUILT: total={plan['total_selected']} page={page_path} manifest={manifest_path}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
