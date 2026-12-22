#!/usr/bin/env python3
"""4-scenario empty-directory E2E regression tests for kaoyan-skills.

Scenarios:
  1. 数一 + 英一 + 408 (active profile pointer, zero per-subject env vars)
  2. 数三 + 英二 + 经济学 (Math III prob, dual-exam scores, en2 多项对应 + writing, re-init preserves custom quotas)
  3. 不考数学的文科组合 (math disabled, vocab + politics + major weekly review)
  4. 仅安装写作和词汇 (copied standalone without other skills or presets/)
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

    def run_raw(script: Path, args: list[str], env: dict[str, str], cwd: Path | None = None) -> subprocess.CompletedProcess:
        merged = os.environ.copy()
        merged["PYTHONUTF8"] = "1"
        for k in ("KAOYAN_PROFILE", "KAOYAN_MATH_INDEX_CSV", "KAOYAN_MATH_DATA_DIR", "KAOYAN_VOCAB_DATA_DIR"):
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


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        scenario_1_math1_en1_408(base)
        scenario_2_math3_en2_econ(base)
        scenario_3_humanities_no_math(base)
        scenario_4_standalone_writing_vocab(base)
        scenario_5_audit_regressions(base)
    print("PASS: 5-scenario E2E suite (math1+en1+408, math3+en2+econ, humanities-no-math, standalone writing+vocab, audit 01/03 regressions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
