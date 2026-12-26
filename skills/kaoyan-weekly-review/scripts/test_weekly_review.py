#!/usr/bin/env python3
"""Self-test suite for kaoyan-weekly-review."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WEEKLY_SCRIPT = SCRIPT_DIR / "weekly_review.py"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from weekly_review import (  # noqa: E402
    ANSWER_DIVIDER,
    _resolve_tz,
    body_name,
    extract_math_stem,
    find_spoilers,
    has_spoiler,
    load_cooldown_ids,
    load_major,
    load_math,
    load_politics,
    make_plan,
    render_page,
    resolve_config,
    today_in_tz,
    validate_pair,
    write_build_pair,
    write_json,
)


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
        bp = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "build", "--plan", str(bad_plan_file), "--output-dir", str(root / "bad-out")], capture_output=True, text=True, encoding="utf-8")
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
        r_pv1 = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "plan", "--config", str(pv_cfg), "--now", "2026-10-06", "--output", str(pv_out / "preview.json")], capture_output=True, text=True, encoding="utf-8")
        assert r_pv1.returncode == 0, r_pv1.stdout + r_pv1.stderr
        r_pv_bad = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "plan", "--config", str(pv_cfg), "--now", "2026-10-06", "--output", str(pv_out / "manifest-preview.json")], capture_output=True, text=True, encoding="utf-8")
        assert r_pv_bad.returncode == 1 and not (pv_out / "manifest-preview.json").exists(), r_pv_bad.stdout + r_pv_bad.stderr
        r_pv2 = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "plan", "--config", str(pv_cfg), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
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
        r_cp = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "plan", "--config", str(cross_math_cfg), "--now", "2026-10-06", "--output", str(cross_plan_file)], capture_output=True, text=True, encoding="utf-8")
        assert r_cp.returncode == 0
        r_cb_bad = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "build", "--config", str(cross_math_cfg), "--plan", str(cross_plan_file), "--filter-current-exam"], capture_output=True, text=True, encoding="utf-8")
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
        assert subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "plan", "--config", str(mv_cfg), "--now", "2026-10-06", "--output", str(old_plan_p)], capture_output=True, text=True, encoding="utf-8").returncode == 0
        # Foreign schema rejected as --config
        r_fcfg = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "plan", "--config", str(old_plan_p), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
        assert r_fcfg.returncode != 0 and "kaoyan-weekly-review-v3" in r_fcfg.stderr, r_fcfg.stdout + r_fcfg.stderr
        # Narrowing enabled_subjects to ["vocab"] / [] / enabled_modules=[] blocks old plan
        for narrowed in (
            {"enabled_subjects": ["vocab"], "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)}},
            {"enabled_subjects": [], "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)}},
            {"enabled_subjects": ["math", "vocab"], "weekly_review": {"enabled_modules": []}, "paths": {"math_dir": str(math_dir), "vocab_dir": str(vocab_dir), "weekly_output_dir": str(scope_out)}},
        ):
            n_cfg_p = root / "narrow-cfg.json"
            write_json(n_cfg_p, narrowed)
            rn = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "build", "--config", str(n_cfg_p), "--plan", str(old_plan_p), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
            assert rn.returncode == 1 and "已禁用" in rn.stderr, rn.stdout + rn.stderr
        assert not scope_out.exists()
        # Same scope succeeds
        rok = subprocess.run([sys.executable, "-B", str(WEEKLY_SCRIPT), "build", "--config", str(mv_cfg), "--plan", str(old_plan_p), "--now", "2026-10-06"], capture_output=True, text=True, encoding="utf-8")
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
                [sys.executable, "-B", str(WEEKLY_SCRIPT), "build", "--plan", str(tp_file), "--output-dir", str(trav_out)],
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
            [sys.executable, "-B", str(WEEKLY_SCRIPT), "build", "--config", str(grace_cfg), "--now", "2026-10-06"],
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
            [sys.executable, "-B", str(WEEKLY_SCRIPT), "inspect-local", "--config", str(bad_prof)],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r_bprof.returncode != 0 and "Traceback" not in r_bprof.stderr and "AttributeError" not in r_bprof.stderr, r_bprof.stderr
        assert _resolve_tz("+99") is None and _resolve_tz("Etc/GMT+12") is not None

    print("PASS: kaoyan-weekly-review self-test (allowlist stem, expanded anti-spoiler, path-traversal guard, anchor-bounded subheadings, annotated cooldown, 14-day boundary, math exam alias, graceful spoiler skip, non-dict profile guard)")
    return 0



def test_loader_hardening() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # Malformed JSON / non-dict root in load_math and load_major degrade cleanly
        bad_math = root / "bad-math"
        bad_math.mkdir()
        (bad_math / "记录快照.json").write_text("[]", encoding="utf-8")
        assert load_math(bad_math) == ("unavailable", [])
        (bad_math / "记录快照.json").write_text("{broken", encoding="utf-8")
        assert load_math(bad_math) == ("unavailable", [])

        bad_major = root / "bad-major.json"
        bad_major.write_text("[]", encoding="utf-8")
        assert load_major(bad_major, date(2026, 10, 6)) == ("unavailable", [])
        bad_major.write_text("{broken", encoding="utf-8")
        assert load_major(bad_major, date(2026, 10, 6)) == ("unavailable", [])

        # Duplicate math (exam, ident) deduplicated
        dup_math = root / "dup-math"
        dup_math.mkdir()
        write_json(dup_math / "记录快照.json", {
            "tables": [{"name": "数学错题复盘记录", "rows": [
                {"题目": "题1", "题目标识": "b|1", "卷种": "数二", "模块": "高数", "掌握等级": "C｜被动理解", "题干": "求极限"},
                {"题目": "题1重复", "题目标识": "b|1", "卷种": "数学二", "模块": "高数", "掌握等级": "C｜被动理解", "题干": "求极限"},
            ]}]
        })
        st, items = load_math(dup_math)
        assert st == "ok" and len(items) == 1, (st, items)

        # Politics non-digit wrong_count + blank source_kind for 肖1000
        pol_dir = root / "pol"
        pol_dir.mkdir()
        (pol_dir / "questions.csv").write_text(
            "question_id,source_version,source,subject,source_chapter,qtype,question_no,mapped_unit,confirmed_concept,root_cause,performance,my_answer,correct_answer,lesson,first_seen,last_seen,attempt_count,wrong_count,redo_status,last_redo_date,evidence_paths,source_kind,paper_no,question_text,analysis,event_context\n"
            "2027|肖1000|马原|第一章|单选|1,2027,肖1000,马原,第一章,单选,1,导论,矛盾观,概念混淆,误选,A,B,教训,2026-10-02,2026-10-02,1,oops,未重做,,p.jpg,,,干1,,\n",
            encoding="utf-8",
        )
        pst, pitems = load_politics(pol_dir)
        assert pst == "ok" and len(pitems) == 1, (pst, pitems)

        # Strict --now date validation rejects trailing garbage
        try:
            today_in_tz("2026-10-06xyz")
            raise AssertionError("Expected SystemExit for garbage --now")
        except SystemExit:
            pass
        assert today_in_tz("2026-10-06") == date(2026, 10, 6)
    print("PASS: kaoyan-weekly-review loader hardening")
    return 0


def main() -> int:
    rc = run_self_test()
    if rc != 0:
        return rc
    return test_loader_hardening()


if __name__ == "__main__":
    raise SystemExit(main())
