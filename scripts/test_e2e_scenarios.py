#!/usr/bin/env python3
"""6-scenario empty-directory E2E regression tests for kaoyan-skills.

Scenarios:
  1. 数一 + 英一 + 408 (active profile pointer, zero per-subject env vars)
  2. 数三 + 英二 + 经济学 (Math III prob, dual-exam scores, en2 多项对应 + writing, re-init preserves custom quotas)
  3. 不考数学的文科组合 (math disabled, vocab + politics + major weekly review)
  4. 仅安装写作和词汇 (copied standalone without other skills or presets/)
  5. 跨卷索引隔离与增量启用科目回归 (math index exam isolation, exam switch preset refresh, incremental weekly_review sync)
  6. Issue #3/#4/#8 完整性与看板集成回归 (math replay/collision/atomic conflict, vocab dry-run/count, strict KAOYAN_PROFILE errors, writing score validation, quota switch, dashboard wrapper)
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "skills"
INIT_SCRIPT = ROOT / "scripts/init_workspace.py"


def run_py(script: Path, args: list[str], env: dict[str, str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    merged["PYTHONUTF8"] = "1"
    for k in (
        "KAOYAN_PROFILE",
        "KAOYAN_MATH_DATA_DIR",
        "KAOYAN_VOCAB_DATA_DIR",
        "KAOYAN_READING_DATA_DIR",
        "KAOYAN_WRITING_DATA_DIR",
        "WRITING_DATA_DIR",
        "KAOYAN_POLITICS_DATA_DIR",
        "KAOYAN_MAJOR_DATA_DIR",
        "KAOYAN_POLITICS_ESSAY_HANDBOOK",
        "KAOYAN_MATH_INDEX_CSV",
    ):
        merged.pop(k, None)
    merged.update(env)
    proc = subprocess.run(
        [sys.executable, "-B", str(script), *args],
        cwd=str(cwd) if cwd else None,
        env=merged,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Command failed ({script.name} {args}) rc={proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc


def run_raw(script: Path, args: list[str], env: dict[str, str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    merged["PYTHONUTF8"] = "1"
    for k in (
        "KAOYAN_PROFILE",
        "KAOYAN_MATH_INDEX_CSV",
        "KAOYAN_MATH_DATA_DIR",
        "KAOYAN_VOCAB_DATA_DIR",
        "KAOYAN_READING_DATA_DIR",
        "KAOYAN_WRITING_DATA_DIR",
        "WRITING_DATA_DIR",
        "KAOYAN_POLITICS_DATA_DIR",
        "KAOYAN_MAJOR_DATA_DIR",
        "KAOYAN_POLITICS_ESSAY_HANDBOOK",
    ):
        merged.pop(k, None)
    merged.update(env)
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        cwd=str(cwd) if cwd else None,
        env=merged,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )


def scenario_1_math1_en1_408(base: Path) -> None:
    ws = base / "s1-math1-en1-408"
    ptr = base / "s1-pointer.json"
    env = {"KAOYAN_PROFILE_POINTER": str(ptr)}

    run_py(INIT_SCRIPT, [
        "--dir", str(ws),
        "--subjects", "math,vocab,reading,writing,politics,major",
        "--math-exam", "数学一",
        "--english-exam", "en1",
        "--major-name", "408",
        "--set-default",
    ], env)
    assert ptr.is_file()
    profile = json.loads((ws / "profile.json").read_text(encoding="utf-8"))
    assert profile["exam_profile"]["math"] == "数学一"
    assert profile["exam_profile"]["school"] == ""
    assert profile["presets"]["math_index"] is None  # must NOT auto-bind Math II preset!
    assert "概率论与数理统计" in profile["weekly_review"]["quotas"]["math_modules"]

    # NO per-subject env vars from here on! Every skill must resolve via active pointer.
    math_bundle = base / "s1-math-bundle.json"
    math_live = base / "s1-math-live.json"
    math_manifest = base / "s1-math-manifest.json"
    src_url = "sources/2025-m1.md"
    bundle = {
        "protocol": "kaoyan-math-review-bundle-v3",
        "batch_id": "s1-b1",
        "exam": "数学一",
        "questions": [{
            "key": "m1-p1",
            "title": "2025数学一概率第1题",
            "exam": "数学一",
            "module": "概率论与数理统计",
            "chapter": "随机变量及其分布",
            "stem": "设随机变量 $X$ 服从标准正态分布，求 $P(|X|<1)$ 的表达式。",
            "feedback": "未区分对称区间。",
            "old_cause_change": "首次出现。",
            "next_action": "画密度曲线标出对称区间。",
            "write": True,
            "source": {"page_id": "2025-m1", "page_title": "2025数学一", "question_label": "第1题", "url": src_url},
            "observation": {"attempt_at": "2026-10-01", "outcome": "做错", "no_hints": True, "key_steps_complete": False, "verified": True, "evidence": "草稿直接写出单侧概率。"},
            "prior_attempts": [],
            "history_complete": True,
            "unresolved_causes": ["对称区间转换"],
            "event": "new",
            "mastery": "C｜被动理解",
            "diagnosis": {
                "错误类型": "条件、概念或计算错误",
                "深层错因": ["条件—方法映射"],
                "核心诊断": "未将双侧概率转写为分布函数差。",
                "错因机制指纹": "F1{机制族=对称区间漏转｜最早误判=直接读单侧值｜决定性关系=对称性给双倍积分｜缺失动作=画密度区间｜失分后果=概率少一半}",
            },
            "diagnosis_confirmed": True,
            "deep_dive": "#### 完整推导\n\n利用偶函数对称性得 $2\\Phi(1)-1$。",
        }],
        "summaries": [],
        "transfers": [],
    }
    live = {"schema_signature": "local-v1", "database_page_id": "local-db", "rows": {"2025-m1|第1题": []}, "pages": {}, "readonly_page_ids": []}
    math_bundle.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    math_live.write_text(json.dumps(live, ensure_ascii=False), encoding="utf-8")

    rb = SKILLS_DIR / "kaoyan-math-review/scripts/review_bundle.py"
    ls = SKILLS_DIR / "kaoyan-math-review/scripts/local_store.py"
    run_py(rb, ["manifest", "--bundle", str(math_bundle), "--live", str(math_live), "--output", str(math_manifest)], env)
    run_py(ls, ["--manifest", str(math_manifest)], env)
    run_py(ls, ["--check"], env)

    # Reading en1 (via pointer)
    att = base / "s1-att.jsonl"
    err = base / "s1-err.jsonl"
    att.write_text(json.dumps({"attempt_id": "s1-en1-2024-t1", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-01"}, ensure_ascii=False) + "\n", encoding="utf-8")
    err.write_text(json.dumps({
        "attempt_id": "s1-en1-2024-t1", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1",
        "item": "21", "item_type": "例证题", "root_cause": "推理", "detail_cause": "例子表层冒充论点",
        "result": "做错", "lesson": "先找论点句", "date": "2026-10-01",
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    stats_py = SKILLS_DIR / "kaoyan-reading/scripts/stats.py"
    run_py(stats_py, ["upsert-attempt", "--input", str(att)], env)
    run_py(stats_py, ["upsert", "--input", str(err)], env)
    run_py(stats_py, ["validate"], env)

    # 408 cross-year Q1 distinct IDs (via pointer)
    req_up = base / "s1-major-up.json"
    req_up.write_text(json.dumps({
        "op": "upsert", "date": "2026-10-01",
        "questions": [
            {"source_page": "数据结构", "source_key": "第1题", "exam_code": "408", "year": "2024", "question_no": "1", "title": "2024-408 Q1", "chapter": "线性表", "kind": "选择题", "question": "2024 题目？", "answer": "C"},
            {"source_page": "数据结构", "source_key": "第1题", "exam_code": "408", "year": "2025", "question_no": "1", "title": "2025-408 Q1", "chapter": "线性表", "kind": "选择题", "question": "2025 题目？", "answer": "A"},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    major_py = SKILLS_DIR / "kaoyan-major-recite/scripts/review.py"
    out_up = json.loads(run_py(major_py, ["--input", str(req_up)], env).stdout)
    assert out_up["count"] == 2 and len(out_up["changed"]) == 2

    # Weekly review build + validate (no --config, auto-discovers pointer!)
    weekly_py = SKILLS_DIR / "kaoyan-weekly-review/scripts/weekly_review.py"
    ins = json.loads(run_py(weekly_py, ["inspect-local", "--format", "json"], env).stdout)
    assert ins["math"]["count"] == 1 and ins["reading"]["count"] == 1 and ins["major"]["count"] == 2
    assert ins["writing"]["note"] == "informational-only"
    run_py(weekly_py, ["build", "--now", "2026-10-05"], env)
    page = ws / "weekly-reviews/weekly-review-2026-10-05.md"
    man = ws / "weekly-reviews/manifest-2026-10-05.json"
    assert page.is_file() and man.is_file()
    run_py(weekly_py, ["validate", "--manifest", str(man), "--page", str(page)], env)
    q_part = page.read_text(encoding="utf-8").partition("## 参考答案与历史诊断（作答后再核对）")[0]
    assert "2\\Phi(1)-1" not in q_part and "P(|X|<1)" in q_part

    # Cross-day redo check on reading
    run_py(stats_py, ["update-redo", "--exam", "en1", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "21", "--status", "重做已对"], env)
    with (ws / "data/reading/errors.csv").open(encoding="utf-8", newline="") as f:
        assert next(csv.DictReader(f))["redo_status"] == "重做已对"


def scenario_2_math3_en2_econ(base: Path) -> None:
    ws = base / "s2-math3-en2-econ"
    ptr = base / "s2-pointer.json"
    env = {"KAOYAN_PROFILE_POINTER": str(ptr)}

    run_py(INIT_SCRIPT, [
        "--dir", str(ws),
        "--subjects", "math,reading,writing,politics,major",
        "--math-exam", "数学三",
        "--english-exam", "en2",
        "--major-name", "经济学",
        "--set-default",
    ], env)

    # Customize quota, re-run init_workspace, verify custom quota is preserved!
    prof_path = ws / "profile.json"
    prof = json.loads(prof_path.read_text(encoding="utf-8"))
    assert prof["presets"]["math_index"] is None
    assert prof["presets"]["writing_templates"] is None
    prof["weekly_review"]["quotas"]["politics"] = 7
    prof_path.write_text(json.dumps(prof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    run_py(INIT_SCRIPT, ["--dir", str(ws), "--subjects", "math,vocab,reading,writing,politics,major"], env)
    prof_after = json.loads(prof_path.read_text(encoding="utf-8"))
    assert prof_after["weekly_review"]["quotas"]["politics"] == 7, "re-init overwrote custom quota!"
    assert "vocab" in prof_after["enabled_subjects"]
    assert "vocab" in prof_after["weekly_review"]["enabled_modules"], "newly added vocab missing from enabled_modules!"

    # Dual-exam same-year Math scores
    ls = SKILLS_DIR / "kaoyan-math-review/scripts/local_store.py"
    run_py(ls, ["--score", "2024", "110", "120", "2026-10-02", "--exam", "数学三", "--basis", "数三自测"], env)
    run_py(ls, ["--score", "2024", "122", "130", "2026-10-03", "--exam", "数学二", "--basis", "数二对比"], env)
    score_csv = (ws / "data/math/真题估分.csv").read_text(encoding="utf-8")
    assert "数学三" in score_csv and "数学二" in score_csv

    # English II 多项对应
    att = base / "s2-att.jsonl"
    err = base / "s2-err.jsonl"
    att.write_text(json.dumps({"attempt_id": "s2-en2-2024-new", "exam": "en2", "year": "2024", "module": "新题型", "unit": "新题型", "variant": "多项对应", "date": "2026-10-02"}, ensure_ascii=False) + "\n", encoding="utf-8")
    err.write_text(json.dumps({
        "attempt_id": "s2-en2-2024-new", "exam": "en2", "year": "2024", "module": "新题型", "unit": "新题型",
        "variant": "多项对应", "item": "41", "item_type": "匹配题", "root_cause": "定位", "detail_cause": "主体混淆",
        "result": "做错", "lesson": "核对人名与观点对应边界", "date": "2026-10-02",
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    stats_py = SKILLS_DIR / "kaoyan-reading/scripts/stats.py"
    run_py(stats_py, ["upsert-attempt", "--input", str(att)], env)
    run_py(stats_py, ["upsert", "--input", str(err)], env)
    run_py(stats_py, ["validate"], env)

    # English II writing check + log
    essay_file = base / "s2-essay.md"
    essay_file.write_text("The bar chart illustrates steady growth in urban parks from 2020 to 2022.\n\nThis trend reflects rising public attention to urban livability and outdoor fitness.\n", encoding="utf-8")
    chk = run_py(SKILLS_DIR / "kaoyan-writing/scripts/essay_check.py", [str(essay_file), "--part", "B", "--exam", "en2"], env)
    assert chk.returncode == 0
    rec_py = SKILLS_DIR / "kaoyan-writing/scripts/records.py"
    run_py(rec_py, ["add", "--year", "2024", "--part", "B", "--template", "none", "--words", "160", "--score", "12", "--issues", "数据事实", "--focus", "核对单位"], env)
    assert (ws / "data/writing/records.csv").is_file()


def scenario_3_humanities_no_math(base: Path) -> None:
    ws = base / "s3-humanities"
    ptr = base / "s3-pointer.json"
    env = {"KAOYAN_PROFILE_POINTER": str(ptr)}
    run_py(INIT_SCRIPT, [
        "--dir", str(ws),
        "--subjects", "vocab,politics,major",
        "--english-exam", "en1",
        "--major-name", "文史综合",
        "--set-default",
    ], env)
    prof = json.loads((ws / "profile.json").read_text(encoding="utf-8"))
    assert prof["exam_profile"]["math"] is None
    assert "math" not in prof["enabled_subjects"]

    # Add 1 vocab word + 1 major question
    vj = base / "s3-vocab.jsonl"
    vj.write_text(json.dumps({"word": "pragmatic", "meaning": "务实的", "pos": "adj.", "level": "新词", "error_types": "熟词僻义", "source": "2024-T1"}, ensure_ascii=False) + "\n", encoding="utf-8")
    run_py(SKILLS_DIR / "kaoyan-vocab/scripts/review.py", ["upsert", "--input", str(vj)], env)

    mj = base / "s3-major.json"
    mj.write_text(json.dumps({
        "op": "upsert", "date": "2026-10-01",
        "questions": [{"source_page": "史学概论", "source_key": "简答1", "title": "史料批判方法", "chapter": "史学方法", "kind": "简答/论述", "question": "简述二重证据法。", "answer": "地下文物与传世文献相互印证。"}],
    }, ensure_ascii=False), encoding="utf-8")
    run_py(SKILLS_DIR / "kaoyan-major-recite/scripts/review.py", ["--input", str(mj)], env)

    weekly_py = SKILLS_DIR / "kaoyan-weekly-review/scripts/weekly_review.py"
    ins = json.loads(run_py(weekly_py, ["inspect-local", "--format", "json"], env).stdout)
    assert ins["math"]["status"] == "disabled"
    assert ins["vocab"]["count"] == 1 and ins["major"]["count"] == 1
    run_py(weekly_py, ["build", "--now", "2026-10-05"], env)
    page = ws / "weekly-reviews/weekly-review-2026-10-05.md"
    man = ws / "weekly-reviews/manifest-2026-10-05.json"
    run_py(weekly_py, ["validate", "--manifest", str(man), "--page", str(page)], env)


def scenario_4_standalone_writing_vocab(base: Path) -> None:
    # Copy ONLY kaoyan-writing and kaoyan-vocab into an isolated dir with NO presets/, NO repo root scripts/
    iso = base / "s4-standalone"
    shutil.copytree(SKILLS_DIR / "kaoyan-writing", iso / "kaoyan-writing")
    shutil.copytree(SKILLS_DIR / "kaoyan-vocab", iso / "kaoyan-vocab")
    env = {"KAOYAN_PROFILE_POINTER": str(base / "s4-no-pointer.json")}

    essay = base / "s4-essay.md"
    essay.write_text("Dear Paul,\n\nI am glad to tell you about our campus reading club.\n\nBest regards,\nLi Ming\n", encoding="utf-8")
    run_py(iso / "kaoyan-writing/scripts/essay_check.py", [str(essay), "--part", "A", "--exam", "en1"], env, cwd=iso / "kaoyan-writing")
    run_py(iso / "kaoyan-writing/scripts/records.py", ["add", "--year", "自拟", "--part", "A", "--template", "none", "--words", "95", "--score", "8", "--issues", "字数分段", "--focus", "补充细节"], env, cwd=iso / "kaoyan-writing")
    assert (iso / "kaoyan-writing/data/records.csv").is_file()

    vj = base / "s4-vocab.jsonl"
    vj.write_text(json.dumps({"word": "resilient", "meaning": "有韧性的", "pos": "adj.", "level": "新词"}, ensure_ascii=False) + "\n", encoding="utf-8")
    run_py(iso / "kaoyan-vocab/scripts/review.py", ["init"], env, cwd=iso / "kaoyan-vocab")
    run_py(iso / "kaoyan-vocab/scripts/review.py", ["upsert", "--input", str(vj)], env, cwd=iso / "kaoyan-vocab")
    run_py(iso / "kaoyan-vocab/scripts/review.py", ["validate"], env, cwd=iso / "kaoyan-vocab")
    assert (iso / "kaoyan-vocab/data/vocab.csv").is_file()


def scenario_5_audit_regressions(base: Path) -> None:
    """Items 01 & 03: math index exam isolation, exam switching, and incremental subject enablement."""
    sum_py = SKILLS_DIR / "math-examiner/scripts/summarize_csv.py"
    weekly_py = SKILLS_DIR / "kaoyan-weekly-review/scripts/weekly_review.py"
    vocab_py = SKILLS_DIR / "kaoyan-vocab/scripts/review.py"

    # Item 01: fresh Math I & Math III profiles must NOT fall back to Math II preset
    for exam in ("数学一", "数学三"):
        d = base / f"s5-idx-{exam}"
        d.mkdir()
        (d / "profile.json").write_text(
            json.dumps({"exam_profile": {"math": exam}, "presets": {"math_index": None}}, ensure_ascii=False),
            encoding="utf-8",
        )
        r = run_raw(sum_py, ["--relaxed"], {"KAOYAN_PROFILE_POINTER": str(base / "s5-no-ptr.json")}, cwd=d)
        assert r.returncode == 2 and "禁止回退到数学二预设" in r.stderr and "chapter_points" not in r.stdout, r.stdout + r.stderr

    # Item 01: Math II default succeeds and includes source_csv / source_origin
    d2 = base / "s5-idx-m2"
    d2.mkdir()
    (d2 / "profile.json").write_text(
        json.dumps({"exam_profile": {"math": "数学二"}, "presets": {"math_index": None}}, ensure_ascii=False),
        encoding="utf-8",
    )
    r2 = run_raw(sum_py, ["--relaxed"], {"KAOYAN_PROFILE_POINTER": str(base / "s5-no-ptr.json")}, cwd=d2)
    assert r2.returncode == 0, r2.stderr
    j2 = json.loads(r2.stdout)
    assert j2["source_origin"] == "repo-math2-preset" and "math2-2009-2025" in j2["source_csv"]

    # Item 01: switching Math II -> Math III clears auto-bound preset; custom preset is preserved with [WARN]
    sw_ws = base / "s5-switch-auto"
    sw_ptr = base / "s5-switch-ptr.json"
    env_sw = {"KAOYAN_PROFILE_POINTER": str(sw_ptr)}
    run_py(INIT_SCRIPT, ["--dir", str(sw_ws), "--subjects", "math", "--math-exam", "数学二", "--set-default"], env_sw)
    assert json.loads((sw_ws / "profile.json").read_text(encoding="utf-8"))["presets"]["math_index"] is not None
    run_py(INIT_SCRIPT, ["--dir", str(sw_ws), "--subjects", "math", "--math-exam", "数学三"], env_sw)
    sw_prof = json.loads((sw_ws / "profile.json").read_text(encoding="utf-8"))
    assert sw_prof["presets"]["math_index"] is None
    assert "概率论与数理统计" in sw_prof["weekly_review"]["quotas"]["math_modules"]
    r_sw = run_raw(sum_py, ["--relaxed"], env_sw)
    assert r_sw.returncode == 2 and "禁止回退到数学二预设" in r_sw.stderr

    # Explicit custom CSV overrides profile and labels source_origin=cli
    custom_csv = base / "custom-math3.csv"
    custom_csv.write_text("年份,题号,分值,主章节,知识点,考查角度\n2025,1,5,概率论与数理统计,数字特征 > 方差,直接计算\n", encoding="utf-8")
    r_cli = run_raw(sum_py, [str(custom_csv), "--relaxed"], env_sw)
    assert r_cli.returncode == 0, r_cli.stderr
    j_cli = json.loads(r_cli.stdout)
    assert j_cli["source_origin"] == "cli" and j_cli["source_csv"] == str(custom_csv)

    # Custom presets.math_index preserved with [WARN] on exam switch
    sw_custom = base / "s5-switch-custom"
    env_c = {"KAOYAN_PROFILE_POINTER": str(base / "s5-custom-ptr.json")}
    run_py(INIT_SCRIPT, ["--dir", str(sw_custom), "--subjects", "math", "--math-exam", "数学二", "--set-default"], env_c)
    cp_path = sw_custom / "profile.json"
    cp = json.loads(cp_path.read_text(encoding="utf-8"))
    cp["presets"]["math_index"] = str(custom_csv)
    cp_path.write_text(json.dumps(cp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    warn_proc = run_py(INIT_SCRIPT, ["--dir", str(sw_custom), "--subjects", "math", "--math-exam", "数学三"], env_c)
    assert "[WARN]" in warn_proc.stdout
    assert json.loads(cp_path.read_text(encoding="utf-8"))["presets"]["math_index"] == str(custom_csv)

    # Item 03: math-only workspace adding vocab enables vocab in weekly_review while preserving manual opt-outs & quotas
    inc_ws = base / "s5-inc-vocab"
    env_inc = {"KAOYAN_PROFILE_POINTER": str(base / "s5-inc-ptr.json")}
    run_py(INIT_SCRIPT, ["--dir", str(inc_ws), "--subjects", "math", "--math-exam", "数学二", "--set-default"], env_inc)
    run_py(INIT_SCRIPT, ["--dir", str(inc_ws), "--subjects", "math,vocab"], env_inc)
    ins_empty = json.loads(run_py(weekly_py, ["inspect-local", "--config", str(inc_ws / "profile.json"), "--format", "json"], env_inc).stdout)
    assert ins_empty["vocab"]["status"] == "empty"
    vj = base / "s5-word.jsonl"
    vj.write_text(json.dumps({"word": "candid", "meaning": "坦率的", "pos": "adj.", "level": "新词"}, ensure_ascii=False) + "\n", encoding="utf-8")
    run_py(vocab_py, ["upsert", "--input", str(vj)], env_inc)
    ins_one = json.loads(run_py(weekly_py, ["inspect-local", "--config", str(inc_ws / "profile.json"), "--format", "json"], env_inc).stdout)
    assert ins_one["vocab"]["status"] == "ok" and ins_one["vocab"]["count"] == 1
    pl_one = json.loads(run_py(weekly_py, ["plan", "--config", str(inc_ws / "profile.json")], env_inc).stdout)
    assert len(pl_one["sections"]["vocab"]) == 1
    # Manually disable vocab in enabled_modules + customize quota, re-run init -> preserved, no duplicates
    ip_path = inc_ws / "profile.json"
    ip = json.loads(ip_path.read_text(encoding="utf-8"))
    ip["weekly_review"]["enabled_modules"] = ["math"]
    ip["weekly_review"]["quotas"]["vocab"] = 12
    ip_path.write_text(json.dumps(ip, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    reinit = run_py(INIT_SCRIPT, ["--dir", str(inc_ws), "--subjects", "math,vocab"], env_inc)
    assert "[NOTE]" in reinit.stdout
    ip_after = json.loads(ip_path.read_text(encoding="utf-8"))
    assert ip_after["enabled_subjects"] == ["math", "vocab"]
    assert ip_after["weekly_review"]["enabled_modules"] == ["math"]
    assert ip_after["weekly_review"]["quotas"]["vocab"] == 12


def scenario_6_issue_3_4_regressions(base: Path) -> None:
    math_store_py = SKILLS_DIR / "kaoyan-math-review/scripts/local_store.py"
    math_bundle_py = SKILLS_DIR / "kaoyan-math-review/scripts/review_bundle.py"
    vocab_py = SKILLS_DIR / "kaoyan-vocab/scripts/review.py"
    writing_py = SKILLS_DIR / "kaoyan-writing/scripts/records.py"
    reading_py = SKILLS_DIR / "kaoyan-reading/scripts/stats.py"
    politics_py = SKILLS_DIR / "kaoyan-politics/scripts/politics.py"
    major_py = SKILLS_DIR / "kaoyan-major-recite/scripts/review.py"
    weekly_py = SKILLS_DIR / "kaoyan-weekly-review/scripts/weekly_review.py"
    sum_py = SKILLS_DIR / "math-examiner/scripts/summarize_csv.py"
    lookup_py = SKILLS_DIR / "kaoyan-politics-essay/scripts/lookup_template.py"

    # 1. Issue #3.1: Math 3-day progression -> A via --export-live, stale Day-1 replay blocked,
    #    idempotent latest retry passes, manual body note blocks replay, 2-op batch conflict is atomic.
    m_dir = base / "s6-math"
    m_tmp = base / "s6-math-tmp"
    m_tmp.mkdir()
    no_ptr = {"KAOYAN_PROFILE_POINTER": str(base / "s6-no-ptr.json")}
    diag = {
        "错误类型": "没有思路",
        "深层错因": ["结构识别"],
        "核心诊断": "漏看定义域前提",
        "错因机制指纹": "F1{机制族=条件边界｜最早误判=漏看前提｜决定性关系=前提决定结论｜缺失动作=先写定义域｜失分后果=误套公式}",
    }
    src_q1 = {"page_id": "book/a", "page_title": "习题册A", "question_label": "第1题", "url": "notes/a.md#q1"}
    key_q1 = "book/a|第1题"

    def make_q_batch(batch_id: str, attempt_at: str, outcome: str, prior: list[dict], *,
                     src: dict = src_q1, stem: str = "求 $x^2$ 在定义域内的极值。",
                     no_hints: bool = False, complete: bool = False, unresolved: list[str] | None = None,
                     mastery_val: str | None = "C｜被动理解", diagnosis: dict | None = None,
                     deep_dive: str | None = None, title: str = "极值题A") -> dict:
        q_obj: dict = {
            "key": f"{src['page_id']}|{src['question_label']}",
            "title": title,
            "exam": "数学二",
            "module": "高等数学",
            "chapter": "一元函数微分学",
            "stem": stem,
            "feedback": "核对定义域前提。",
            "old_cause_change": "逐步补齐前提检查。",
            "next_action": "下题先写定义域。",
            "write": True,
            "source": src,
            "observation": {
                "attempt_at": attempt_at,
                "outcome": outcome,
                "no_hints": no_hints,
                "key_steps_complete": complete,
                "verified": True,
                "evidence": f"{attempt_at} 提交作答。",
            },
            "prior_attempts": prior,
            "history_complete": True,
            "unresolved_causes": [] if unresolved is None else unresolved,
            "event": "new",
        }
        if mastery_val is not None:
            q_obj["mastery"] = mastery_val
        if diagnosis is not None:
            q_obj["diagnosis"] = diagnosis
            q_obj["diagnosis_confirmed"] = True
        if deep_dive is not None:
            q_obj["deep_dive"] = deep_dive
        return {"protocol": "kaoyan-math-review-bundle-v3", "batch_id": batch_id, "questions": [q_obj], "summaries": [], "transfers": []}

    def build_and_apply(name: str, batch_obj: dict, keys_csv: str, expect_rc: int = 0) -> tuple[Path, subprocess.CompletedProcess]:
        bp = m_tmp / f"{name}-batch.json"
        lp = m_tmp / f"{name}-live.json"
        mp = m_tmp / f"{name}-manifest.json"
        bp.write_text(json.dumps(batch_obj, ensure_ascii=False), encoding="utf-8")
        run_py(math_store_py, ["--store-dir", str(m_dir), "--export-live", str(lp), "--keys", keys_csv], no_ptr)
        run_py(math_bundle_py, ["gate", str(bp)], no_ptr)
        run_py(math_bundle_py, ["manifest", "--bundle", str(bp), "--live", str(lp), "--output", str(mp)], no_ptr)
        proc = run_raw(math_store_py, ["--store-dir", str(m_dir), "--manifest", str(mp)], no_ptr)
        assert proc.returncode == expect_rc, f"{name}: rc={proc.returncode} out={proc.stdout} err={proc.stderr}"
        return mp, proc

    b1 = make_q_batch("d1", "2026-10-01", "做错", [], unresolved=["漏看前提"], mastery_val="C｜被动理解", diagnosis=diag, deep_dive="#### 完整推导\n先检查定义域再求导。")
    m1, _ = build_and_apply("d1", b1, key_q1)
    # Immediate idempotent retry of d1 succeeds without overwriting
    retry1 = run_raw(math_store_py, ["--store-dir", str(m_dir), "--manifest", str(m1)], no_ptr)
    assert retry1.returncode == 0 and "ALREADY APPLIED" in retry1.stdout, retry1.stdout + retry1.stderr

    obs1 = b1["questions"][0]["observation"]
    b2 = make_q_batch("d2", "2026-10-02", "独立做对", [obs1], no_hints=True, complete=True, unresolved=[], mastery_val="B｜基本掌握但不稳定")
    m2, _ = build_and_apply("d2", b2, key_q1)
    obs2 = b2["questions"][0]["observation"]
    b3 = make_q_batch("d3", "2026-10-03", "独立做对", [obs1, obs2], no_hints=True, complete=True, unresolved=[], mastery_val=None)
    m3, _ = build_and_apply("d3", b3, key_q1)

    snap_d3 = (m_dir / "记录快照.json").read_text(encoding="utf-8")
    csv_d3 = (m_dir / "数学错题复盘记录.csv").read_text(encoding="utf-8")
    assert "A｜稳定掌握" in csv_d3 and ",3," in csv_d3
    # Replay Day-1 manifest on Day-3 A record -> MUST fail and leave everything untouched
    replay_d1 = run_raw(math_store_py, ["--store-dir", str(m_dir), "--manifest", str(m1)], no_ptr)
    assert replay_d1.returncode != 0 and "CONFLICT" in replay_d1.stderr, replay_d1.stdout + replay_d1.stderr
    assert (m_dir / "记录快照.json").read_text(encoding="utf-8") == snap_d3
    assert (m_dir / "数学错题复盘记录.csv").read_text(encoding="utf-8") == csv_d3
    # Weekly review must NOT re-select mastered A question
    wr_plan = json.loads(run_py(weekly_py, ["plan", "--math-dir", str(m_dir), "--output-dir", str(base / "s6-wr-out")], no_ptr).stdout)
    assert wr_plan["total_selected"] == 0, wr_plan

    # Issue #4 P1-2: colliding legacy idents (`book/a|第1题` vs `book_a|第1题`) coexist with distinct hashed filenames
    src_q2 = {"page_id": "book_a", "page_title": "习题册下划线", "question_label": "第1题", "url": "notes/u.md#q1"}
    key_q2 = "book_a|第1题"
    bq2 = make_q_batch("q2-d1", "2026-10-04", "做错", [], src=src_q2, stem="求 $x^3$ 的拐点。", unresolved=["漏二阶导"], mastery_val="C｜被动理解", diagnosis=diag, deep_dive="#### 完整推导\n二阶导变号。", title="拐点题B")
    build_and_apply("q2-d1", bq2, key_q2)
    run_py(math_store_py, ["--store-dir", str(m_dir), "--check"], no_ptr)
    wr_col = json.loads(run_py(weekly_py, ["plan", "--math-dir", str(m_dir), "--output-dir", str(base / "s6-wr-col")], no_ptr).stdout)
    assert wr_col["total_selected"] == 1
    assert "$x^3$" in wr_col["sections"]["math:高等数学"][0]["prompt"]

    # Manual body edit after saving blocks replay of m3 manifest
    body_files = sorted((m_dir / "正文" / "错题").glob("book_a~第1题__*.md"))
    assert len(body_files) == 2
    q1_body_matches = [p for p in body_files if "2026-10-03" in p.read_text(encoding="utf-8")]
    assert len(q1_body_matches) == 1
    q1_body_path = q1_body_matches[0]
    q1_body_path.write_text(q1_body_path.read_text(encoding="utf-8") + "\n个人补充：下次先画符号表。\n", encoding="utf-8")
    edited_bytes = q1_body_path.read_text(encoding="utf-8")
    replay_m3 = run_raw(math_store_py, ["--store-dir", str(m_dir), "--manifest", str(m3)], no_ptr)
    assert replay_m3.returncode != 0 and "CONFLICT" in replay_m3.stderr
    assert q1_body_path.read_text(encoding="utf-8") == edited_bytes

    # 2-question batch where Q2 conflicts leaves Q1 untouched (atomic pre-check)
    src_q3 = {"page_id": "book/new", "page_title": "新题册", "question_label": "第9题", "url": "notes/n.md#q9"}
    key_q3 = "book/new|第9题"
    b_mix = {
        "protocol": "kaoyan-math-review-bundle-v3",
        "batch_id": "mix-atomic",
        "questions": [
            make_q_batch("tmp1", "2026-10-05", "做错", [], src=src_q3, stem="求积分。", unresolved=["换元"], mastery_val="C｜被动理解", diagnosis=diag, deep_dive="#### 完整推导\n换元。", title="新题9")["questions"][0],
            b1["questions"][0],  # conflicts with existing Day-3 q1!
        ],
        "summaries": [],
        "transfers": [],
    }
    mix_bp = m_tmp / "mix-batch.json"
    mix_lp = m_tmp / "mix-live.json"
    mix_mp = m_tmp / "mix-manifest.json"
    mix_bp.write_text(json.dumps(b_mix, ensure_ascii=False), encoding="utf-8")
    run_py(math_store_py, ["--store-dir", str(m_dir), "--export-live", str(mix_lp), "--keys", f"{key_q3},{key_q1}"], no_ptr)
    # Force stale empty live entry for key_q1 so manifest builds a colliding create op
    mix_live = json.loads(mix_lp.read_text(encoding="utf-8"))
    mix_live["rows"][key_q1] = []
    mix_lp.write_text(json.dumps(mix_live, ensure_ascii=False), encoding="utf-8")
    run_py(math_bundle_py, ["manifest", "--bundle", str(mix_bp), "--live", str(mix_lp), "--output", str(mix_mp)], no_ptr)
    before_mix = (m_dir / "记录快照.json").read_text(encoding="utf-8")
    mix_res = run_raw(math_store_py, ["--store-dir", str(m_dir), "--manifest", str(mix_mp)], no_ptr)
    assert mix_res.returncode != 0 and "CONFLICT" in mix_res.stderr
    assert (m_dir / "记录快照.json").read_text(encoding="utf-8") == before_mix
    assert not list((m_dir / "正文" / "错题").glob("book_new~第9题__*.md"))

    # Legacy colliding file detection in --check preserves file untouched
    leg_dir = base / "s6-math-legacy"
    (leg_dir / "正文" / "错题").mkdir(parents=True)
    leg_file = leg_dir / "正文" / "错题" / "book_a~第1题.md"
    leg_file.write_text("legacy shared body", encoding="utf-8")
    (leg_dir / "记录快照.json").write_text(json.dumps({
        "tables": [{"name": "数学错题复盘记录", "rows": [
            {"题目": "A", "题号": "1", "题目标识": "book/a|第1题", "模块": "高等数学"},
            {"题目": "B", "题号": "1", "题目标识": "book_a|第1题", "模块": "高等数学"},
        ]}]
    }, ensure_ascii=False), encoding="utf-8")
    leg_chk = run_raw(math_store_py, ["--store-dir", str(leg_dir), "--check"], no_ptr)
    assert leg_chk.returncode == 1 and "命名碰撞" in leg_chk.stdout and leg_file.read_text(encoding="utf-8") == "legacy shared body"

    # 2. Issue #4 P2-1 & Rule-4: Vocab --count 0 vs omitted vs 7, and upsert --dry-run creates zero files
    v_dry = base / "s6-vocab-dry"
    v_dry_env = {"KAOYAN_VOCAB_DATA_DIR": str(v_dry), "KAOYAN_PROFILE_POINTER": str(base / "s6-no-ptr.json")}
    v_in = base / "s6-vocab-35.jsonl"
    v_in.write_text(
        "\n".join(
            json.dumps({"word": f"word{i:02d}", "meaning": f"义{i}", "pos": "n.", "level": "新词"}, ensure_ascii=False)
            for i in range(1, 36)
        ) + "\n",
        encoding="utf-8",
    )
    run_py(vocab_py, ["upsert", "--input", str(v_in), "--dry-run"], v_dry_env)
    assert not v_dry.exists(), f"dry-run created dir/files: {list(v_dry.rglob('*')) if v_dry.exists() else ''}"

    v_ws = base / "s6-vocab-ws"
    v_ptr = base / "s6-vocab-ptr.json"
    v_env = {"KAOYAN_PROFILE_POINTER": str(v_ptr)}
    run_py(INIT_SCRIPT, ["--dir", str(v_ws), "--subjects", "vocab", "--set-default"], v_env)
    run_py(vocab_py, ["upsert", "--input", str(v_in)], v_env)
    sel_all = run_py(vocab_py, ["select", "--daily", "--count", "0", "--due-only", "--format", "tsv"], v_env).stdout.strip().splitlines()
    sel_def = run_py(vocab_py, ["select", "--daily", "--due-only", "--format", "tsv"], v_env).stdout.strip().splitlines()
    sel_7 = run_py(vocab_py, ["select", "--daily", "--count", "7", "--due-only", "--format", "tsv"], v_env).stdout.strip().splitlines()
    assert len(sel_all) == 35 and len(sel_def) == 20 and len(sel_7) == 7, (len(sel_all), len(sel_def), len(sel_7))

    # 3. Issue #4 P1-1 & P2-5: Explicit bad KAOYAN_PROFILE fails across all 9 scripts without modifying store A;
    #    writing --score validates and normalizes 12/15 and stats skips corrupted legacy score with line warning.
    ws_a = base / "s6-ws-a"
    ptr_a = base / "s6-ptr-a.json"
    env_a = {"KAOYAN_PROFILE_POINTER": str(ptr_a)}
    run_py(INIT_SCRIPT, ["--dir", str(ws_a), "--subjects", "math,vocab,reading,writing,politics,major", "--math-exam", "数学一", "--english-exam", "en1", "--set-default"], env_a)
    run_py(writing_py, ["add", "--year", "2024", "--part", "B", "--template", "5", "--words", "175", "--score", "12/15", "--issues", "数据事实", "--focus", "先算倍数"], env_a)
    csv_a = ws_a / "data/writing/records.csv"
    before_a = csv_a.read_bytes()
    assert b",12," in before_a
    # Invalid scores rejected before writing
    for bad_sc in ("abc", "16/15", "-2"):
        r_sc = run_raw(writing_py, ["add", "--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", bad_sc, "--issues", "拼写", "--focus", "自检"], env_a)
        assert r_sc.returncode != 0 and csv_a.read_bytes() == before_a

    missing_prof = base / "does-not-exist-profile.json"
    bad_prof_env = {"KAOYAN_PROFILE_POINTER": str(ptr_a), "KAOYAN_PROFILE": str(missing_prof)}
    for sc, sc_args in [
        (writing_py, ["add", "--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", "7", "--issues", "拼写", "--focus", "自检"]),
        (math_store_py, ["--check"]),
        (reading_py, ["validate"]),
        (vocab_py, ["stats"]),
        (politics_py, ["validate", "--scope", "data"]),
        (major_py, ["--input", "-"]),
        (weekly_py, ["inspect-local"]),
        (sum_py, ["--relaxed"]),
        (lookup_py, ["--list"]),
    ]:
        r_bad = run_raw(sc, sc_args, bad_prof_env)
        assert r_bad.returncode != 0 and "does-not-exist-profile.json" in (r_bad.stdout + r_bad.stderr), f"{sc.name}: {r_bad.stdout} {r_bad.stderr}"
    assert csv_a.read_bytes() == before_a

    # Corrupted historical score warns with line number while computing valid stats
    csv_a.write_text(csv_a.read_text(encoding="utf-8") + "2026-10-02,2023,B,4,170,badscore,句式重复,换句式,,\n", encoding="utf-8")
    r_st = run_raw(writing_py, ["stats"], env_a)
    assert r_st.returncode == 0 and "Part B 估分: 平均 12.0" in r_st.stdout and "第 3 行" in r_st.stderr, r_st.stdout + r_st.stderr

    # 4. Issue #4 Rules 1 & 2: init_workspace.py quota switch (Math II <-> Math I), custom quota preserved,
    #    explicit --target-year / --timezone updates and echoes effective values.
    q_ws = base / "s6-quota-ws"
    q_env = {"KAOYAN_PROFILE_POINTER": str(base / "s6-q-ptr.json")}
    run_py(INIT_SCRIPT, ["--dir", str(q_ws), "--subjects", "math", "--math-exam", "数学二"], q_env)
    run_py(INIT_SCRIPT, ["--dir", str(q_ws), "--subjects", "math", "--math-exam", "数学一"], q_env)
    p_m1 = json.loads((q_ws / "profile.json").read_text(encoding="utf-8"))
    assert p_m1["weekly_review"]["quotas"]["math_modules"] == {"高等数学": 4, "线性代数": 3, "概率论与数理统计": 3}, p_m1
    run_py(INIT_SCRIPT, ["--dir", str(q_ws), "--subjects", "math", "--math-exam", "数学二"], q_env)
    p_m2 = json.loads((q_ws / "profile.json").read_text(encoding="utf-8"))
    assert p_m2["weekly_review"]["quotas"]["math_modules"] == {"高等数学": 5, "线性代数": 5}, p_m2
    # Custom quota preserved on switch
    p_m2["weekly_review"]["quotas"]["math_modules"] = {"高等数学": 6, "线性代数": 2}
    (q_ws / "profile.json").write_text(json.dumps(p_m2, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sw_keep = run_py(INIT_SCRIPT, ["--dir", str(q_ws), "--subjects", "math", "--math-exam", "数学一"], q_env).stdout
    p_cust = json.loads((q_ws / "profile.json").read_text(encoding="utf-8"))
    assert p_cust["weekly_review"]["quotas"]["math_modules"] == {"高等数学": 6, "线性代数": 2} and "math_quota_total=8" in sw_keep
    # Explicit target_year & timezone update; omitted flags preserve them
    upd_tz = run_py(INIT_SCRIPT, ["--dir", str(q_ws), "--subjects", "math", "--target-year", "2028", "--timezone", "UTC"], q_env).stdout
    assert "target_year=2028" in upd_tz and "timezone=UTC" in upd_tz
    run_py(INIT_SCRIPT, ["--dir", str(q_ws), "--subjects", "math"], q_env)
    p_keep = json.loads((q_ws / "profile.json").read_text(encoding="utf-8"))
    assert p_keep["exam_profile"]["target_year"] == 2028 and p_keep["timezone"] == "UTC"

    # 5. Root dashboard wrapper + init_workspace --with-dashboard integration
    dash_root_py = ROOT / "scripts/dashboard.py"
    d_ws = base / "s6-dash-ws"
    d_env = {"KAOYAN_PROFILE_POINTER": str(base / "s6-dash-ptr.json")}
    init_d = run_py(INIT_SCRIPT, ["--dir", str(d_ws), "--subjects", "vocab,reading", "--english-exam", "en2", "--with-dashboard", "--exam-date", "2026-12-19"], d_env)
    assert "scripts/dashboard.py build" in init_d.stdout
    d_prof = json.loads((d_ws / "profile.json").read_text(encoding="utf-8"))
    assert d_prof["dashboard"]["output"] == "./views/dashboard.html" and d_prof["integrations"]["notion"]["enabled"] is False
    b1_out = run_py(dash_root_py, ["build", "--config", str(d_ws / "profile.json"), "--now", "2026-10-06"], d_env).stdout
    b2_out = run_py(dash_root_py, ["build", "--config", str(d_ws / "profile.json"), "--if-stale", "--now", "2026-10-06"], d_env).stdout
    assert b1_out.startswith("BUILT:") and b2_out.startswith("UP_TO_DATE:")
    assert (d_ws / "views" / "dashboard.html").is_file()

    # 6. Issue #8: passing active-profile.json pointer or {} via KAOYAN_PROFILE fails fast with zero fallback writes
    b_ws = base / "s6-ws-b"
    b_ptr = base / "s6-ptr-b.json"
    env_b = {"KAOYAN_PROFILE_POINTER": str(b_ptr)}
    run_py(INIT_SCRIPT, ["--dir", str(b_ws), "--subjects", "math,writing,reading", "--set-default"], env_b)
    b_writing_csv = b_ws / "data/writing/records.csv"
    b_before = b_writing_csv.read_bytes()
    empty_json = base / "empty-obj.json"
    empty_json.write_text("{}", encoding="utf-8")
    for label, bad_cfg in [("pointer", b_ptr), ("empty", empty_json)]:
        bad_env = {"KAOYAN_PROFILE_POINTER": str(b_ptr), "KAOYAN_PROFILE": str(bad_cfg)}
        for sc, sc_args in [
            (writing_py, ["add", "--year", "2024", "--part", "B", "--template", "5", "--words", "176", "--score", "12/15", "--issues", "数据事实", "--focus", "先算倍数"]),
            (reading_py, ["validate"]),
            (math_store_py, ["--score", "2024", "108", "120", "2026-10-01", "--exam", "数学二"]),
            (vocab_py, ["stats"]),
            (politics_py, ["validate", "--scope", "data"]),
            (major_py, ["--input", "-"]),
            (dash_root_py, ["inspect"]),
            (weekly_py, ["plan"]),
        ]:
            rb = run_raw(sc, sc_args, bad_env)
            assert rb.returncode != 0, f"{label} {sc.name} should have failed! stdout={rb.stdout} stderr={rb.stderr}"
    assert b_writing_csv.read_bytes() == b_before
    # Valid profile missing paths.vocab_dir must refuse writing into skill-local data/
    no_vocab_env = {"KAOYAN_PROFILE_POINTER": str(b_ptr), "KAOYAN_PROFILE": str(b_ws / "profile.json")}
    r_nv = run_raw(vocab_py, ["stats"], no_vocab_env)
    assert r_nv.returncode != 0 and "paths.vocab_dir" in (r_nv.stdout + r_nv.stderr), r_nv.stdout + r_nv.stderr
    # Verify skill-local data directories were NOT created
    for sk in ("kaoyan-writing", "kaoyan-reading", "kaoyan-math-review", "kaoyan-vocab"):
        assert not (ROOT / "skills" / sk / "data").exists(), f"polluted skill data dir: {sk}"

    # 7. Issue #8.2: updating workspace without --subjects preserves existing subject set & math_quota_total=0
    w2 = base / "s6-w2"
    w2_env = {"KAOYAN_PROFILE_POINTER": str(base / "s6-w2-ptr.json")}
    run_py(INIT_SCRIPT, ["--dir", str(w2), "--subjects", "writing,vocab", "--english-exam", "en2"], w2_env)
    upd_w2 = run_py(INIT_SCRIPT, ["--dir", str(w2), "--with-dashboard", "--target-year", "2028"], w2_env).stdout
    w2_prof = json.loads((w2 / "profile.json").read_text(encoding="utf-8"))
    assert w2_prof["enabled_subjects"] == ["writing", "vocab"], w2_prof
    assert w2_prof["exam_profile"]["target_year"] == 2028
    assert "math_quota_total=0" in upd_w2, upd_w2
    assert not (w2 / "data/math").exists() and not (w2 / "data/reading").exists() and not (w2 / "data/politics").exists() and not (w2 / "data/major").exists()


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        scenario_1_math1_en1_408(base)
        scenario_2_math3_en2_econ(base)
        scenario_3_humanities_no_math(base)
        scenario_4_standalone_writing_vocab(base)
        scenario_5_audit_regressions(base)
        scenario_6_issue_3_4_regressions(base)
    print("PASS: 6-scenario E2E suite (math1+en1+408, math3+en2+econ, humanities-no-math, standalone writing+vocab, audit 01/03 regressions, issue #3/#4 regressions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
