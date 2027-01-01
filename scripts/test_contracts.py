#!/usr/bin/env python3
"""Cross-skill contract tests and negative proofs for enforceable architecture gates."""

from __future__ import annotations

import csv
import importlib.util
import itertools
import json
import os
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import sync_shared  # noqa: E402
import verify_repo  # noqa: E402


def _load_module(name: str, path: Path):
    parent = str(path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _read_csv_header(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return next(csv.reader(fh))


def test_workspace_header_parity() -> None:
    writing_mod = _load_module("_contract_writing", ROOT / "skills/kaoyan-writing/scripts/records.py")
    vocab_mod = _load_module("_contract_vocab", ROOT / "skills/kaoyan-vocab/scripts/review.py")
    reading_mod = _load_module("_contract_reading", ROOT / "skills/kaoyan-reading/scripts/stats.py")
    politics_mod = _load_module("_contract_politics", ROOT / "skills/kaoyan-politics/scripts/politics.py")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ws = tmp / "ws"
        env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_") and k != "WRITING_DATA_DIR"}
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["KAOYAN_PROFILE_POINTER"] = str(tmp / "no-ptr.json")
        r = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "init_workspace.py"), "--dir", str(ws)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        assert r.returncode == 0, r.stderr + r.stdout

        assert _read_csv_header(ws / "data/writing/records.csv") == writing_mod.FIELDS
        assert _read_csv_header(ws / "data/vocab/vocab.csv") == vocab_mod.VOCAB_FIELDS
        assert _read_csv_header(ws / "data/reading/errors.csv") == reading_mod.ERROR_FIELDS
        assert _read_csv_header(ws / "data/reading/attempts.csv") == reading_mod.ATTEMPT_FIELDS
        assert _read_csv_header(ws / "data/politics/data/questions.csv") == politics_mod.QUESTIONS_FIELDS
        assert _read_csv_header(ws / "data/politics/data/attempts.csv") == politics_mod.ATTEMPTS_FIELDS


def test_weekly_dashboard_parity() -> None:
    weekly_mod = _load_module("_contract_weekly", ROOT / "skills/kaoyan-weekly-review/scripts/weekly_review.py")
    dash_scripts = str(ROOT / "skills/kaoyan-dashboard/scripts")
    if dash_scripts not in sys.path:
        sys.path.insert(0, dash_scripts)
    from dashboard_core import adapters as dash_adapters

    # 1. All 9 spoiler patterns rejected identically
    spoiler_samples = [
        "参考答案：B",
        "答案：C",
        "### 解析\n步骤如下",
        "### 答案解析\n详情",
        "**完整推导**\n一步一步",
        "【参考答案】42",
        "本题答案为 A。",
        "综上，故选 B。",
        "证明：设 x > 0",
    ]
    for sample in spoiler_samples:
        assert weekly_mod.has_spoiler(sample), f"weekly missed spoiler: {sample}"
        assert dash_adapters._has_spoiler(sample), f"dashboard missed spoiler: {sample}"
    assert weekly_mod.SPOILER_REGEXES == dash_adapters.SPOILER_REGEXES

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # 2. Math stem file with spoiler rejected by BOTH weekly_review and dashboard
        math_dir = root / "math"
        stem_dir = math_dir / "正文" / "题干"
        stem_dir.mkdir(parents=True)
        ident = "book|1"
        (stem_dir / weekly_mod.body_name(ident)).write_text("求极限。\n\n【答案】1", encoding="utf-8")
        (math_dir / "记录快照.json").write_text(
            json.dumps({
                "tables": [{
                    "name": "数学错题复盘记录",
                    "rows": [{"题目": "题1", "题目标识": ident, "卷种": "数学二", "模块": "高数", "掌握等级": "C｜被动理解"}],
                }]
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        w_stem = weekly_mod.extract_math_stem(math_dir, ident, {}, [ident])
        assert not weekly_mod.has_spoiler(w_stem)
        d_math = dash_adapters.load_math(math_dir, dash_adapters.SourceTracker(), date(2026, 10, 6))
        assert d_math["items"][0]["stem_md"] == ""
        assert any("检测到答案或诊断标记" in w for w in d_math["warnings"])

        # 3. In-prompt ### 1. / ### 2. subheadings accepted identically
        sub_uid = "major:Q_SUB"
        sub_prompt = "### 1. 第一问\n\n说明原理。\n\n### 2. 第二问\n\n说明边界。"
        sub_manifest = {
            "schema": "kaoyan-weekly-review-v3",
            "artifact_kind": "build",
            "generated_date": "2026-10-01",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"major": "专业课"},
            "sections": {"major": [{"uid": sub_uid, "title": "复合问", "prompt": sub_prompt, "answer_note": "答"}]},
            "selected_ids": [sub_uid],
            "total_selected": 1,
        }
        sub_page = weekly_mod.render_page(sub_manifest)
        assert weekly_mod.validate_pair(sub_manifest, sub_page) == []
        assert dash_adapters._validate_weekly_page(sub_manifest, sub_page) == []

        # 4. Cooldown parity: orphan excluded, annotated valid sheet kept in cooldown (but hidden from practice_items), math:数二 normalized
        wk_dir = root / "weekly"
        wk_dir.mkdir()
        # (a) Annotated valid sheet with legacy math:数二 UID
        ann_m = {
            "schema": "kaoyan-weekly-review-v3",
            "artifact_kind": "build",
            "generated_date": "2026-10-01",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"math:高等数学": "高等数学"},
            "sections": {"math:高等数学": [{"uid": "math:数二|b|9", "title": "题9", "prompt": "求导。", "answer_note": "答"}]},
            "selected_ids": ["math:数二|b|9"],
            "total_selected": 1,
        }
        ann_md = weekly_mod.render_page(ann_m).replace("求导。", "求导。\n\n我的答案：x")
        (wk_dir / "manifest-2026-10-01-100000.json").write_text(json.dumps(ann_m, ensure_ascii=False), encoding="utf-8")
        (wk_dir / "weekly-review-2026-10-01-100000.md").write_text(ann_md, encoding="utf-8")

        # (b) Orphan manifest (missing paired .md)
        orp_m = {
            "schema": "kaoyan-weekly-review-v3",
            "artifact_kind": "build",
            "generated_date": "2026-10-02",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"vocab": "英语难词"},
            "sections": {"vocab": [{"uid": "vocab:orphan", "title": "orphan", "prompt": "`orphan`", "answer_note": "答"}]},
            "selected_ids": ["vocab:orphan"],
            "total_selected": 1,
        }
        (wk_dir / "manifest-2026-10-02-100000.json").write_text(json.dumps(orp_m, ensure_ascii=False), encoding="utf-8")

        w_cd = weekly_mod.load_cooldown_ids(wk_dir, date(2026, 10, 6), 14)
        d_wk = dash_adapters.load_weekly(wk_dir, dash_adapters.SourceTracker(), date(2026, 10, 6), 14)
        d_cd = {row["uid"] for row in d_wk["cooldown"]}
        assert w_cd == {"math:数学二|b|9"}, w_cd
        assert d_cd == w_cd, (d_cd, w_cd)
        ann_sheet = next(s for s in d_wk["sheets"] if s["suffix"] == "2026-10-01-100000")
        assert ann_sheet["status"] == "warning" and ann_sheet["practice_items"] == []

        # 5. Anchorless v2 / schema-less sheets: manifest prompt spoilers and body mismatches must be rejected
        v2_dir = root / "weekly-v2"
        v2_dir.mkdir()
        # (a) Sanitized .md + spoiler inside manifest prompt (Codex PR #15 P2 regression)
        v2_spoiler_m = {
            "schema": "kaoyan-weekly-review-v2",
            "artifact_kind": "build",
            "generated_date": "2026-10-03",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"math:高等数学": "高等数学"},
            "sections": {
                "math:高等数学": [
                    {"uid": "math:数学二|b|10", "title": "极限题", "prompt": "求极限。\n\n参考答案：1", "answer_note": "1"}
                ]
            },
            "selected_ids": ["math:数学二|b|10"],
            "total_selected": 1,
        }
        v2_clean_md = (
            "# 考研周复盘练习（2026-10-03）\n\n"
            "## 1. 高等数学（1 项）\n\n"
            "### 1. 极限题\n\n"
            "求极限。\n\n"
            "---\n\n"
            "## 参考答案与历史诊断（作答后再核对）\n\n"
        )
        w_v2_sp_errs = weekly_mod.validate_pair(v2_spoiler_m, v2_clean_md)
        assert any("泄露答案/诊断字段" in e for e in w_v2_sp_errs), w_v2_sp_errs
        assert any("正文与 manifest 题干不一致" in e for e in w_v2_sp_errs), w_v2_sp_errs
        d_v2_sp_errs = dash_adapters._validate_weekly_page(v2_spoiler_m, v2_clean_md)
        assert d_v2_sp_errs == w_v2_sp_errs, (d_v2_sp_errs, w_v2_sp_errs)
        (v2_dir / "manifest-2026-10-03-100000.json").write_text(json.dumps(v2_spoiler_m, ensure_ascii=False), encoding="utf-8")
        (v2_dir / "weekly-review-2026-10-03-100000.md").write_text(v2_clean_md, encoding="utf-8")

        # (b) Anchorless v2 body mismatch without spoiler
        v2_mismatch_m = {
            "schema": "kaoyan-weekly-review-v2",
            "artifact_kind": "build",
            "generated_date": "2026-10-04",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"major": "专业课"},
            "sections": {"major": [{"uid": "major:Q2", "title": "原理题", "prompt": "题干B", "answer_note": "答"}]},
            "selected_ids": ["major:Q2"],
            "total_selected": 1,
        }
        v2_mismatch_md = (
            "# 考研周复盘练习（2026-10-04）\n\n"
            "## 1. 专业课（1 项）\n\n"
            "### 1. 原理题\n\n"
            "题干A\n\n"
            "---\n\n"
            "## 参考答案与历史诊断（作答后再核对）\n\n"
        )
        assert weekly_mod.validate_pair(v2_mismatch_m, v2_mismatch_md)
        assert dash_adapters._validate_weekly_page(v2_mismatch_m, v2_mismatch_md)
        (v2_dir / "manifest-2026-10-04-100000.json").write_text(json.dumps(v2_mismatch_m, ensure_ascii=False), encoding="utf-8")
        (v2_dir / "weekly-review-2026-10-04-100000.md").write_text(v2_mismatch_md, encoding="utf-8")

        # (c) Clean matching multi-section anchorless v2 pair (with --- inside prompt)
        v2_ok_m = {
            "schema": "kaoyan-weekly-review-v2",
            "artifact_kind": "build",
            "generated_date": "2026-10-05",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"vocab": "英语难词", "major": "专业课"},
            "sections": {
                "vocab": [{"uid": "vocab:lucid", "title": "lucid", "prompt": "`lucid`", "answer_note": "清晰的"}],
                "major": [{"uid": "major:Q3", "title": "复合题", "prompt": "第一问\n\n---\n\n第二问", "answer_note": "答"}],
            },
            "selected_ids": ["vocab:lucid", "major:Q3"],
            "total_selected": 2,
        }
        v2_ok_md = (
            "# 考研周复盘练习（2026-10-05）\n\n"
            "## 1. 英语难词（1 项）\n\n"
            "### 1. lucid\n\n"
            "`lucid`\n\n"
            "## 2. 专业课（1 项）\n\n"
            "### 1. 复合题\n\n"
            "第一问\n\n---\n\n第二问\n\n"
            "---\n\n"
            "## 参考答案与历史诊断（作答后再核对）\n\n"
        )
        assert weekly_mod.validate_pair(v2_ok_m, v2_ok_md) == []
        assert dash_adapters._validate_weekly_page(v2_ok_m, v2_ok_md) == []
        (v2_dir / "manifest-2026-10-05-100000.json").write_text(json.dumps(v2_ok_m, ensure_ascii=False), encoding="utf-8")
        (v2_dir / "weekly-review-2026-10-05-100000.md").write_text(v2_ok_md, encoding="utf-8")

        d_v2 = dash_adapters.load_weekly(v2_dir, dash_adapters.SourceTracker(), date(2026, 10, 6), 14)
        by_suf = {s["suffix"]: s for s in d_v2["sheets"]}
        assert by_suf["2026-10-03-100000"]["status"] == "warning" and by_suf["2026-10-03-100000"]["practice_items"] == []
        assert by_suf["2026-10-04-100000"]["status"] == "warning" and by_suf["2026-10-04-100000"]["practice_items"] == []
        assert by_suf["2026-10-05-100000"]["status"] == "valid"
        assert [it["uid"] for it in by_suf["2026-10-05-100000"]["practice_items"]] == ["vocab:lucid", "major:Q3"]


def test_major_schedule_parity() -> None:
    """The dashboard recomputes major-recite's schedule from raw events; both must agree on every history."""
    recite = _load_module("_contract_recite", ROOT / "skills/kaoyan-major-recite/scripts/review.py")
    dash_scripts = str(ROOT / "skills/kaoyan-dashboard/scripts")
    if dash_scripts not in sys.path:
        sys.path.insert(0, dash_scripts)
    from dashboard_core import adapters as dash_adapters

    intervals = [1, 3, 7, 14, 30]
    question = {"version": 1, "changed_on": "2026-01-01"}
    store = {"intervals": intervals, "questions": {"Q": question}}
    shared_fields = ("state", "rating", "next_review", "review_count", "problem_count", "version_reviews")

    def both(reviews: list[tuple[int, str, bool]]) -> dict:
        events = [
            {"date": f"2026-01-{day:02d}", "rating": rating, "complete": complete, "issue": "", "version": 1}
            for day, rating, complete in reviews
        ]
        official = recite.summarize(store, "Q", events)
        shown = dash_adapters._summarize_major_question(question, events, intervals)
        assert {k: official[k] for k in shared_fields} == {k: shown[k] for k in shared_fields}, reviews
        return shown

    assert both([(day, "熟练", True) for day in (1, 2, 3, 4)])["next_review"] == "2026-01-05"
    outcomes = list(itertools.product(recite.RATINGS, (True, False)))
    for days in ((1, 2, 3, 4), (1, 2, 5, 12), (1, 1, 2, 9)):
        for combo in itertools.product(outcomes, repeat=len(days)):
            both([(day, rating, complete) for day, (rating, complete) in zip(days, combo)])


def test_negative_gate_proofs() -> None:
    # Unmarked duplicate shared helper must be caught
    dup_hits = sync_shared.find_unmarked_duplicates("def _resolve_tz(x):\n    return None\n", "skills/demo/scripts/x.py")
    assert len(dup_hits) == 1 and "_resolve_tz" in dup_hits[0], dup_hits
    marked_ok = sync_shared.find_unmarked_duplicates(
        "# >>> SHARED: resolve_tz >>>\ndef _resolve_tz(x):\n    return None\n# <<< SHARED: resolve_tz <<<\n",
        "skills/demo/scripts/x.py",
    )
    assert marked_ok == [], marked_ok

    # Non-standalone import must be caught; stdlib, intra-skill, and allowlisted optional must pass
    iso_bad = verify_repo.check_standalone_imports_source(
        "def f():\n    import shared_plumbing\n",
        "skills/demo/scripts/x.py",
        set(),
        set(),
    )
    assert len(iso_bad) == 1 and "shared_plumbing" in iso_bad[0], iso_bad
    iso_ok = verify_repo.check_standalone_imports_source(
        "import json\nimport local_helper\nimport fitz\n",
        "skills/kaoyan-hv-analysis/scripts/md_to_pdf.py",
        {"local_helper"},
        {"fitz"},
    )
    assert iso_ok == [], iso_ok


def test_internal_work_files_gate() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "docs" / "plan").mkdir(parents=True)
        (root / "docs" / "GOAL.md").touch()
        (root / "docs" / "plan" / "notes.md").touch()
        assert verify_repo.check_internal_work_files(root) == []

        blocked = [
            "GOAL.md", "PROGRESS.md", "TASK_POOL.md", "ARCHITECTURE_DECISIONS.md",
            "decisions.tsv", "AGENTS.md", "HANDOFF.md", "REGRESSIONS.md",
            "fix-workerd-hang-wip.diff", ".audit/worker.tsv", "plan/notes.md",
            "handoff/archive/notes.md", "wip-scripts/draft.py",
            "scripts/merge_audit.py", "scripts/audit-trail.mjs",
        ]
        for rel in blocked:
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        errors = verify_repo.check_internal_work_files(root)
        assert errors == [f"INTERNAL_WORK_FILE: {rel}" for rel in sorted(blocked)], errors


def _edge_errors(docs: dict[str, str], edges: list[dict]) -> list[str]:
    with tempfile.TemporaryDirectory() as td:
        skills = Path(td)
        for rel, text in docs.items():
            path = skills / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (skills / "edges.json").write_text(
            json.dumps({"schema": "kaoyan-skills-edges-v1", "edges": edges}, ensure_ascii=False), encoding="utf-8"
        )
        return verify_repo.check_skill_edges(skills)


def test_skill_edges_gate() -> None:
    docs = {
        "demo/SKILL.md": "用户标出难词时，连同原句交给demo-vocab。",
        "demo-vocab/SKILL.md": "难词入库。",
        "demo-vocab/references/modules/intake.md": "接收 `demo` 的难词和原句。",
        "demo-board/SKILL.md": "只读看板。",
    }
    handoff = {"from": "demo", "to": "demo-vocab", "kind": "handoff", "when": "用户标出难词", "carries": ["难词", "原句"]}
    reads = {"from": "demo-board", "to": "demo-vocab", "kind": "reads", "files": ["vocab.csv"]}
    assert _edge_errors(docs, [handoff, reads]) == []

    # Each bad input breaks exactly one of the four checks.
    named_without_edge = {**docs, "demo-board/SKILL.md": "写入交给 `demo`。"}
    errors = _edge_errors(named_without_edge, [handoff, reads])
    assert len(errors) == 1 and "EDGE_MISSING" in errors[0] and "demo-board name demo;" in errors[0], errors

    # Naming demo-vocab must not count as naming demo.
    one_way = {**docs, "demo-vocab/references/modules/intake.md": "demo-vocab 接收难词和原句。"}
    errors = _edge_errors(one_way, [handoff, reads])
    assert len(errors) == 1 and "EDGE_ONE_WAY" in errors[0] and "docs of demo-vocab never name demo" in errors[0], errors

    # Appending the sibling's name is not enough: the receiver must also state what it receives.
    name_only = {**docs, "demo-vocab/references/modules/intake.md": "相关技能：demo"}
    errors = _edge_errors(name_only, [handoff, reads])
    assert len(errors) == 1 and "EDGE_FIELDS" in errors[0] and "demo-vocab" in errors[0] and "原句" in errors[0], errors

    errors = _edge_errors(docs, [handoff])
    assert len(errors) == 1 and "EDGE_ISOLATED: demo-board" in errors[0], errors

    # A table that cannot be checked must fail instead of passing silently.
    for bad in (
        {**handoff, "carries": []},
        {**handoff, "when": ""},
        {**reads, "files": []},
        {**handoff, "to": "no-such-skill"},
        {**handoff, "kind": "mentions"},
    ):
        assert _edge_errors(docs, [handoff, reads, bad]), bad


def main() -> int:
    test_workspace_header_parity()
    test_weekly_dashboard_parity()
    test_major_schedule_parity()
    test_negative_gate_proofs()
    test_internal_work_files_gate()
    test_skill_edges_gate()
    print("PASS: cross-skill contracts (csv-headers, spoiler-9, subheadings, cooldown-parity, major-schedule-parity, uid-norm, gate-negatives, internal-work-files, skill-edges)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
