#!/usr/bin/env python3
"""Isolated regression suite for kaoyan-dashboard (strictly read-only, zero CDN)."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
DASH_PY = Path(__file__).with_name("dashboard.py")


def run_dash(args: list[str], env: dict[str, str] | None = None, *, script: Path = DASH_PY, cwd: Path | None = None) -> subprocess.CompletedProcess:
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
    ):
        merged.pop(k, None)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        env=merged,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def snapshot_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def extract_data(html: str) -> dict:
    m = re.search(r"window\.DATA = (\{.*?\});</script>", html, re.S)
    assert m, "missing window.DATA JSON block"
    # Must be strict valid JSON with zero custom string unescaping needed.
    return json.loads(m.group(1))


def hashed_name(ident: str) -> str:
    stem = re.sub(r'[\\/:*?"<>|]', "_", ident.replace("|", "~")).strip()
    h = hashlib.sha256(ident.encode("utf-8")).hexdigest()[:8]
    return f"{stem}__{h}.md"


def seed_full_workspace(ws: Path) -> None:
    data = ws / "data"
    # Math: snapshot + hashed bodies + colliding legacy file + mastered A + score + XSS payload
    md = data / "math"
    (md / "正文" / "错题").mkdir(parents=True)
    (md / "正文" / "题干").mkdir(parents=True)
    (md / "正文" / "报告").mkdir(parents=True)
    k1 = "book/a|第1题"
    k2 = "book_a|第1题"
    k3 = "2024-m1|第17题"
    (md / "正文" / "题干" / hashed_name(k1)).write_text("求 $\\lim_{x\\to 0}\\frac{\\sin x}{x}$。", encoding="utf-8")
    (md / "正文" / "错题" / hashed_name(k1)).write_text("### 作答记录｜2026-10-01\n$$\\int_0^1 x^2\\,dx = \\frac{1}{3}$$\n</script><img src=x onerror=alert(1)>", encoding="utf-8")
    (md / "正文" / "题干" / hashed_name(k2)).write_text("求 $x^3$ 的拐点。", encoding="utf-8")
    (md / "正文" / "错题" / hashed_name(k2)).write_text("二阶导变号测试。", encoding="utf-8")
    (md / "正文" / "题干" / hashed_name(k3)).write_text("设 $X \\sim P(\\lambda)$，求 $E(X^2)$。", encoding="utf-8")
    (md / "正文" / "错题" / hashed_name(k3)).write_text("已稳定掌握题目。", encoding="utf-8")
    (md / "正文" / "报告" / "2024-paper.md").write_text("## 数学一真题归纳\n\n仅覆盖测试题。", encoding="utf-8")
    (md / "记录快照.json").write_text(
        json.dumps(
            {
                "tables": [
                    {
                        "name": "数学错题复盘记录",
                        "rows": [
                            {"题目": "极限题A", "题号": "1", "题目标识": k1, "卷种": "数学二", "模块": "高等数学", "章节": "极限", "错误类型": "计算错误", "深层错因": ["计算自检"], "核心诊断": "漏符号", "掌握等级": "C｜被动理解", "重复状态": "仍在重复", "date:首次复盘:start": "2026-10-01", "date:最近复盘:start": "2026-10-05", "复盘次数": 2},
                            {"题目": "拐点题B", "题号": "1", "题目标识": k2, "卷种": "数学二", "模块": "高等数学", "章节": "导数", "错误类型": "没有思路", "掌握等级": "D｜结构缺失", "重复状态": "首次出现", "date:首次复盘:start": "2026-10-02", "date:最近复盘:start": "2026-10-02", "复盘次数": 1},
                            {"题目": "已掌握泊松题", "题号": "17", "题目标识": k3, "卷种": "数学一", "模块": "概率论与数理统计", "章节": "数字特征", "错误类型": "条件、概念或计算错误", "掌握等级": "A｜稳定掌握", "重复状态": "", "date:首次复盘:start": "2026-09-25", "date:最近复盘:start": "2026-10-03", "复盘次数": 3},
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (md / "真题估分.csv").write_text("年份,卷种,估分下限,估分上限,口径,批改日期,依据\n2024,数学一,115,125,估分,2026-10-05,测试\n", encoding="utf-8")
    # Also place a decoy CSV that must NOT be summed with snapshot
    (md / "数学真题错题复盘记录.csv").write_text(
        "题目,题号,题目标识,卷种,模块\n假重复,9,fake|9,数学一,高等数学\n",
        encoding="utf-8",
    )

    # Reading: 2 attempts (1 clean + 1 with 3 error items sharing 1 error_group) across en1 & en2
    rd = data / "reading"
    rd.mkdir(parents=True)
    (rd / "attempts.csv").write_text(
        "attempt_id,exam,year,module,unit,variant,date,time_minutes,score_actual,score_low,score_high,review_page\n"
        "a-clean,en1,2024,阅读,Text 1,,2026-10-03,15,10,,,\n"
        "a-new,en2,2024,新题型,新题型,多项对应,2026-10-04,18,4,,,\n",
        encoding="utf-8",
    )
    (rd / "errors.csv").write_text(
        "attempt_id,exam,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group\n"
        "a-new,en2,2024,新题型,新题型,多项对应,41,匹配题,定位,主体混淆,做错,,先核人名,2026-10-04,未重做,,g-shift\n"
        "a-new,en2,2024,新题型,新题型,多项对应,42,匹配题,定位,连带错位,做错,,先核人名,2026-10-04,重做仍错,,g-shift\n"
        "a-new,en2,2024,新题型,新题型,多项对应,43,匹配题,定位,连带错位,做错,,先核人名,2026-10-04,未重做,,g-shift\n",
        encoding="utf-8",
    )

    # Vocab: 2 due words + 1 future word + first vs repair logs + .grade-pending warning
    vd = data / "vocab"
    vd.mkdir(parents=True)
    (vd / "vocab.csv").write_text(
        "word,meaning,pos,level,error_types,source,mnemonic,example,next_review,review_count,added_date,updated_date\n"
        "obscure,晦涩的,adj.,新词,熟词僻义,2024-T1,,,2026-10-05,0,2026-10-01,2026-10-05\n"
        "yield,让步；产生,v.,模糊,一词多义,2024-T2,,,,1,2026-10-02,2026-10-04\n"
        "resilient,有韧性的,adj.,已熟练,无,2024-T3,,,2026-10-20,3,2026-10-01,2026-10-03\n",
        encoding="utf-8",
    )
    (vd / "review_log.csv").write_text(
        "timestamp,session_id,word,quiz_type,phase,result,user_answer,expected,error_type\n"
        "2026-10-04T09:00:00,s1,yield,meaning,first,uncertain,产生？,让步；产生,一词多义\n"
        "2026-10-04T09:10:00,s1,yield,context,repair,mastered,让步,让步；产生,\n",
        encoding="utf-8",
    )
    (vd / ".grade-pending").mkdir()

    # Writing: duplicate row preserved + 12/15 + bad score row
    wd = data / "writing"
    wd.mkdir(parents=True)
    (wd / "records.csv").write_text(
        "date,year,part,template,words,score,issues,focus,note,source\n"
        "2026-10-03,2024,B,5,176,12/15,数据事实;句式重复,先算倍数,,\n"
        "2026-10-03,2024,B,5,176,12/15,数据事实;句式重复,先算倍数,,\n"
        "2026-10-04,2023,A,1,98,badval,拼写,检查冠词,,\n",
        encoding="utf-8",
    )

    # Politics: custom workbook + status_only_redo
    pd = data / "politics" / "data"
    pd.mkdir(parents=True)
    (pd / "questions.csv").write_text(
        "question_id,source_version,source,subject,source_chapter,qtype,question_no,mapped_unit,confirmed_concept,root_cause,performance,my_answer,correct_answer,lesson,first_seen,last_seen,attempt_count,wrong_count,redo_status,last_redo_date,evidence_paths,source_kind,paper_no,question_text,analysis,event_context\n"
        "2027|自编习题集|马原|第一章|单选|1,2027,自编习题集,马原,第一章,单选,1,导论,矛盾观,概念混淆,单选误选,A,B,区分同一性与斗争性,2026-10-02,2026-10-02,1,1,重做仍错,2026-10-04,p.jpg,习题集,,测试政治题干,,\n",
        encoding="utf-8",
    )
    (pd / "attempts.csv").write_text(
        "attempt_id,timestamp,batch_id,question_id,attempt_type,performance,my_answer,correct_answer,root_cause,evidence_paths,lesson,analysis,event_context\n"
        "b1|q1|initial,2026-10-02T10:00:00,b1,2027|自编习题集|马原|第一章|单选|1,initial,单选误选,A,B,概念混淆,p.jpg,区分同一性与斗争性,,\n",
        encoding="utf-8",
    )
    (pd / "summary.md").write_text("# 政治总结\n\n暂无正式收录。\n", encoding="utf-8")

    # Major: effective/superseded event + saved today plan + paused item
    mj = data / "major"
    mj.mkdir(parents=True)
    (mj / "recite-store.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "intervals": [1, 3, 7, 14, 30],
                "questions": {
                    "Q1": {"title": "OS 死锁四个必要条件", "chapter": "进程管理", "kind": "简答/论述", "question": "写出死锁的四个必要条件。", "answer": "互斥、占有并等待、非抢占、循环等待。", "version": 2, "state": "待复习", "changed_on": "2026-10-03"},
                    "Q2": {"title": "暂停题", "chapter": "存储", "kind": "简答/论述", "question": "忽略。", "answer": "", "version": 1, "state": "暂停", "changed_on": "2026-10-01"},
                },
                "events": [
                    {"id": "e1", "qid": "Q1", "version": 1, "date": "2026-10-01", "rating": "忘记", "complete": True, "issue": "旧版遗漏"},
                    {"id": "e2", "qid": "Q1", "version": 1, "date": "2026-10-01", "rating": "模糊", "complete": True, "issue": "修正", "supersedes": "e1"},
                ],
                "plans": {
                    "p-today": {"plan_id": "p-today", "date": "2026-10-06", "minutes": 5, "tasks": [{"id": "Q1", "title": "OS 死锁四个必要条件", "minutes": 5, "whole": True, "version": 2}]},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Weekly review: valid exact-suffix pair generated 2026-10-01 (cooldown 14 => active through 2026-10-14, released 2026-10-15)
    wk = ws / "weekly-reviews"
    wk.mkdir(parents=True)
    m_obj = {
        "schema": "kaoyan-weekly-review-v3",
        "generated_date": "2026-10-01",
        "cooldown_days": 14,
        "skipped_in_cooldown": 0,
        "section_labels": {"math:高等数学": "高等数学"},
        "sections": {"math:高等数学": [{"uid": "math:数学二|book/a|第1题", "title": "极限题A", "prompt": "求 $\\lim_{x\\to 0}\\frac{\\sin x}{x}$。", "answer_note": "参考答案：1。"}]},
        "selected_ids": ["math:数学二|book/a|第1题"],
        "total_selected": 1,
    }
    (wk / "manifest-2026-10-01-090000.json").write_text(json.dumps(m_obj, ensure_ascii=False), encoding="utf-8")
    (wk / "weekly-review-2026-10-01-090000.md").write_text(
        "# 考研周复盘练习（2026-10-01）\n\n## 1. 高等数学（1 项）\n\n### 1. 极限题A\n<!-- kaoyan-item: math:数学二|book/a|第1题 -->\n\n求 $\\lim_{x\\to 0}\\frac{\\sin x}{x}$。\n\n---\n\n## 参考答案与历史诊断（作答后再核对）\n\n1. **极限题A**：参考答案：1。\n",
        encoding="utf-8",
    )

    (ws / "profile.json").write_text(
        json.dumps(
            {
                "schema": "kaoyan-skills-profile-v1",
                "exam_profile": {"math": "数学一", "english": "en2", "major_name": "408", "school": "", "target_year": 2027, "exam_date": "2026-12-19"},
                "timezone": "Asia/Shanghai",
                "enabled_subjects": ["math", "vocab", "reading", "writing", "politics", "major"],
                "paths": {
                    "math_dir": "./data/math",
                    "vocab_dir": "./data/vocab",
                    "reading_dir": "./data/reading",
                    "writing_dir": "./data/writing",
                    "politics_dir": "./data/politics",
                    "major_store": "./data/major/recite-store.json",
                    "weekly_output_dir": "./weekly-reviews",
                },
                "weekly_review": {"cooldown_days": 14, "filter_current_exam": False},
                "dashboard": {"mode": "static", "output": "./views/dashboard.html", "refresh": "manual", "resources": []},
                "integrations": {"notion": {"enabled": False, "mode": "mirror", "subjects": [], "target_ref": ""}},
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        ws = base / "ws"
        seed_full_workspace(ws)
        no_ptr = {"KAOYAN_PROFILE_POINTER": str(base / "no-ptr.json")}

        # 1. Read-only immutability + build + zero CDN + inline KaTeX + XSS escape
        before_data = snapshot_tree(ws / "data")
        before_wk = snapshot_tree(ws / "weekly-reviews")
        r1 = run_dash(["build", "--config", str(ws / "profile.json"), "--now", "2026-10-06"], no_ptr)
        assert r1.returncode == 0 and r1.stdout.startswith("BUILT:"), r1.stdout + r1.stderr
        assert snapshot_tree(ws / "data") == before_data, "dashboard modified study data!"
        assert snapshot_tree(ws / "weekly-reviews") == before_wk, "dashboard modified weekly-reviews!"

        out_html = ws / "views" / "dashboard.html"
        assert out_html.is_file() and not (ws / "views" / "stamp.js").exists()
        html = out_html.read_text(encoding="utf-8")
        assert not out_html.read_bytes().startswith(b"\xef\xbb\xbf")
        assert "data:font/woff2;base64," in html, "KaTeX WOFF2 fonts not inlined!"
        assert "window.katex" in html or "katex" in html
        assert not re.search(r"https?://(?:cdn|unpkg|jsdelivr|fonts\.googleapis|fonts\.gstatic)", html, re.I), "CDN leak detected!"
        assert "</script><img src=x onerror=alert(1)>" not in html, "unescaped XSS payload!"
        assert "\\u003c/script\\u003e" in html

        model = extract_data(html)
        assert len(model["tables"]["math"]) == 3  # decoy CSV not summed!
        assert any(r["status"].startswith("A") for r in model["tables"]["math"])
        assert model["tables"]["reading"][0]["exam"] == "en2"
        assert any(w.startswith("难词库存在未决评分事务") for w in model["quality_warnings"])
        assert any("重做仍错" in w for w in model["quality_warnings"])
        assert any("score 异常" in w for w in model["quality_warnings"])
        assert len(model["tables"]["writing"]) == 3  # duplicate row preserved!
        assert model["tables"]["writing"][0]["score_display"] == "12"
        assert len(model["today"]["plan"]) == 1  # saved today plan Q1
        assert len(model["weekly"]["sheets"]) == 1 and model["weekly"]["sheets"][0]["status"] == "valid"
        assert model["weekly"]["cooldown"][0]["release_date"] == "2026-10-15"

        # 2. Reading event_group vs item count check
        rcard = next(c for c in model["cards"] if c["subject"] == "reading")
        assert "3 条明细 / 1 个事件" in rcard["lines"][0]["v"], rcard

        # 3. --if-stale skips when unchanged, rebuilds on markdown edit and cross-midnight
        r_skip = run_dash(["build", "--config", str(ws / "profile.json"), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_skip.returncode == 0 and r_skip.stdout.startswith("UP_TO_DATE:"), r_skip.stdout + r_skip.stderr
        k2_body = ws / "data/math/正文/错题" / hashed_name("book_a|第1题")
        k2_body.write_text("二阶导变号测试。", encoding="utf-8")  # same
        k2_body.write_text("二阶导变号新注。", encoding="utf-8")  # changed same byte len!
        r_md = run_dash(["build", "--config", str(ws / "profile.json"), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_md.returncode == 0 and r_md.stdout.startswith("BUILT:"), r_md.stdout + r_md.stderr
        r_day13 = run_dash(["build", "--config", str(ws / "profile.json"), "--if-stale", "--now", "2026-10-14"], no_ptr)
        assert r_day13.returncode == 0 and r_day13.stdout.startswith("BUILT:"), r_day13.stdout + r_day13.stderr
        m_d13 = extract_data(out_html.read_text(encoding="utf-8"))
        assert len(m_d13["weekly"]["cooldown"]) == 1  # still active on D+13
        r_day = run_dash(["build", "--config", str(ws / "profile.json"), "--if-stale", "--now", "2026-10-15"], no_ptr)
        assert r_day.returncode == 0 and r_day.stdout.startswith("BUILT:"), r_day.stdout + r_day.stderr
        m_rel = extract_data(out_html.read_text(encoding="utf-8"))
        assert m_rel["weekly"]["cooldown"] == []  # released on D+14!

        # 4. Refuse to overwrite foreign HTML without generator marker
        foreign = base / "foreign.html"
        foreign.write_text("<html><body>user file</body></html>", encoding="utf-8")
        r_for = run_dash(["build", "--config", str(ws / "profile.json"), "--output", str(foreign), "--now", "2026-10-06"], no_ptr)
        assert r_for.returncode == 2 and "user file" in foreign.read_text(encoding="utf-8")

        # 4b. Issue #10: pre-existing stamp.js must remain untouched and dashboard must not create stamp.js
        stamp_dir = base / "with-user-stamp"
        stamp_dir.mkdir()
        user_stamp = stamp_dir / "stamp.js"
        user_stamp.write_text("const sample = 'original';", encoding="utf-8")
        r_st = run_dash(["build", "--config", str(ws / "profile.json"), "--output", str(stamp_dir / "dashboard.html"), "--now", "2026-10-06"], no_ptr)
        assert r_st.returncode == 0 and (stamp_dir / "dashboard.html").is_file()
        assert user_stamp.read_text(encoding="utf-8") == "const sample = 'original';", "dashboard overwrote user stamp.js!"

        # 4c. Issue #10: --if-stale rebuilds on dashboard.title change AND .grade-pending removal/reappearance
        prof_path = ws / "profile.json"
        orig_prof = json.loads(prof_path.read_text(encoding="utf-8"))
        # First baseline build at 2026-10-06
        assert run_dash(["build", "--config", str(prof_path), "--now", "2026-10-06"], no_ptr).returncode == 0
        assert run_dash(["build", "--config", str(prof_path), "--if-stale", "--now", "2026-10-06"], no_ptr).stdout.startswith("UP_TO_DATE:")
        orig_prof.setdefault("dashboard", {})["title"] = "改名后的学习库"
        prof_path.write_text(json.dumps(orig_prof, ensure_ascii=False), encoding="utf-8")
        r_title = run_dash(["build", "--config", str(prof_path), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_title.returncode == 0 and r_title.stdout.startswith("BUILT:"), r_title.stdout + r_title.stderr
        assert extract_data(out_html.read_text(encoding="utf-8"))["workspace_name"] == "改名后的学习库"
        gp_dir = ws / "data/vocab/.grade-pending"
        shutil.rmtree(gp_dir)
        r_gp_rm = run_dash(["build", "--config", str(prof_path), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_gp_rm.returncode == 0 and r_gp_rm.stdout.startswith("BUILT:"), r_gp_rm.stdout + r_gp_rm.stderr
        assert not any(".grade-pending" in w for w in extract_data(out_html.read_text(encoding="utf-8"))["quality_warnings"])
        gp_dir.mkdir()
        r_gp_add = run_dash(["build", "--config", str(prof_path), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_gp_add.returncode == 0 and r_gp_add.stdout.startswith("BUILT:"), r_gp_add.stdout + r_gp_add.stderr
        assert any(".grade-pending" in w for w in extract_data(out_html.read_text(encoding="utf-8"))["quality_warnings"])

        # 4d. Issue #10: reading all-resolved shows 0明细 / 0事件 and empty members=[] while total_count > 0
        z_ws = base / "zero-cards"
        seed_full_workspace(z_ws)
        err_csv = z_ws / "data/reading/errors.csv"
        err_csv.write_text(err_csv.read_text(encoding="utf-8").replace("未重做", "重做已对").replace("重做仍错", "重做已对"), encoding="utf-8")
        v_csv = z_ws / "data/vocab/vocab.csv"
        v_csv.write_text(
            "word,meaning,pos,level,error_types,source,mnemonic,example,next_review,review_count,added_date,updated_date\n"
            "obscure,晦涩的,adj.,新词,熟词僻义,2024-T1,,,2026-12-01,0,2026-10-01,2026-10-05\n"
            "yield,让步；产生,v.,模糊,一词多义,2024-T2,,,2026-12-01,1,2026-10-02,2026-10-04\n"
            "resilient,有韧性的,adj.,已熟练,无,2024-T3,,,2026-12-01,3,2026-10-01,2026-10-03\n",
            encoding="utf-8",
        )
        p_csv = z_ws / "data/politics/data/questions.csv"
        p_csv.write_text(p_csv.read_text(encoding="utf-8").replace("未重做", "重做已对").replace("重做仍错", "重做已对"), encoding="utf-8")
        mj_p = z_ws / "data/major/recite-store.json"
        mj_obj = json.loads(mj_p.read_text(encoding="utf-8"))
        mj_obj["events"].append({"id": "z-ok", "qid": "Q1", "version": 1, "date": "2026-10-05", "rating": "熟练", "complete": True})
        mj_p.write_text(json.dumps(mj_obj, ensure_ascii=False), encoding="utf-8")
        assert run_dash(["build", "--config", str(z_ws / "profile.json"), "--now", "2026-10-06"], no_ptr).returncode == 0
        zm = extract_data((z_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        z_cards = {c["subject"]: c for c in zm["cards"]}
        assert z_cards["reading"]["headline"] == 0 and "0 条明细 / 0 个事件" in z_cards["reading"]["lines"][0]["v"]
        for s_k in ("reading", "vocab", "politics", "major"):
            assert z_cards[s_k]["headline"] == 0 and z_cards[s_k]["members"] == [] and z_cards[s_k]["total_count"] > 0, (s_k, z_cards[s_k])

        # 4e. Issue #7: half-question NOT done, v1 done NOT v2 done, latest saved plan wins (a3 after z2)
        m7_ws = base / "major7"
        seed_full_workspace(m7_ws)
        m7_p = m7_ws / "data/major/recite-store.json"
        m7_obj = {
            "schema": 1,
            "intervals": [1, 3, 7, 14, 30],
            "questions": {
                "A": {"title": "题A", "chapter": "c", "kind": "简答/论述", "question": "qA", "answer": "aA", "version": 1, "state": "待复习", "changed_on": "2026-10-01"},
                "B": {"title": "题B", "chapter": "c", "kind": "简答/论述", "question": "qB", "answer": "aB", "version": 1, "state": "待复习", "changed_on": "2026-10-01"},
            },
            "events": [
                {"id": "b1:0", "qid": "A", "version": 1, "date": "2026-10-01", "rating": "熟练", "complete": False, "plan_id": "z1"},
            ],
            "plans": {
                "z1": {"plan_id": "z1", "date": "2026-10-01", "minutes": 10, "tasks": [
                    {"id": "A", "title": "题A", "minutes": 5, "whole": True, "version": 1},
                    {"id": "B", "title": "题B", "minutes": 5, "whole": True, "version": 1},
                ]},
            },
        }
        m7_p.write_text(json.dumps(m7_obj, ensure_ascii=False), encoding="utf-8")
        assert run_dash(["build", "--config", str(m7_ws / "profile.json"), "--now", "2026-10-01"], no_ptr).returncode == 0
        m7_plan = {t["label"]: t for t in extract_data((m7_ws / "views/dashboard.html").read_text(encoding="utf-8"))["today"]["plan"]}
        assert m7_plan["题A"]["done"] is False and m7_plan["题A"]["has_partial"] is True
        # Upgrade A to v2, mark v1 complete, add z2 then a3 -> dashboard picks a3, v2 is NOT done
        m7_obj["questions"]["A"]["version"] = 2
        m7_obj["events"].append({"id": "b2:0", "qid": "A", "version": 1, "date": "2026-10-01", "rating": "熟练", "complete": True, "plan_id": "z1"})
        m7_obj["plans"]["z2"] = {"plan_id": "z2", "date": "2026-10-01", "minutes": 5, "tasks": [{"id": "A", "title": "题A", "minutes": 5, "whole": True, "version": 2}]}
        m7_obj["plans"]["a3"] = {"plan_id": "a3", "date": "2026-10-01", "minutes": 3, "tasks": [{"id": "A", "title": "题A", "minutes": 3, "whole": False, "version": 2}]}
        m7_p.write_text(json.dumps(m7_obj, ensure_ascii=False), encoding="utf-8")
        assert run_dash(["build", "--config", str(m7_ws / "profile.json"), "--now", "2026-10-01"], no_ptr).returncode == 0
        m7_plan2 = extract_data((m7_ws / "views/dashboard.html").read_text(encoding="utf-8"))["today"]["plan"]
        assert len(m7_plan2) == 1 and "a3" in m7_plan2[0]["id"] and m7_plan2[0]["done"] is False

        # 4f. Issue #9: tampered weekly manifest flagged warning and excluded from cooldown; multi-section items use 1-based section numbering
        w9_ws = base / "weekly9"
        seed_full_workspace(w9_ws)
        wk_dir = w9_ws / "weekly-reviews"
        bad_m_path = wk_dir / "manifest-2026-10-01-090000.json"
        bad_m = json.loads(bad_m_path.read_text(encoding="utf-8"))
        bad_m["total_selected"] = 1
        bad_m["selected_ids"] = ["vocab:other"]
        bad_m_path.write_text(json.dumps(bad_m, ensure_ascii=False), encoding="utf-8")
        assert run_dash(["build", "--config", str(w9_ws / "profile.json"), "--now", "2026-10-06"], no_ptr).returncode == 0
        w9m = extract_data((w9_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        assert w9m["weekly"]["sheets"][0]["status"] == "warning"
        assert w9m["weekly"]["sheets"][0]["practice_items"] == []
        assert all(c["uid"] != "vocab:other" for c in w9m["weekly"]["cooldown"])

        # Restore valid 2-section manifest + page to verify section-local item index
        sec_m = {
            "schema": "kaoyan-weekly-review-v3",
            "artifact_kind": "build",
            "generated_date": "2026-10-02",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"vocab": "英语难词", "major": "专业课"},
            "sections": {
                "vocab": [{"uid": "vocab:obscure", "title": "obscure", "prompt": "`obscure`", "answer_note": "晦涩"}],
                "major": [{"uid": "major:Q1", "title": "菲克第一定律", "prompt": "第一小问\n\n---\n\n第二小问", "answer_note": "答"}],
            },
            "selected_ids": ["vocab:obscure", "major:Q1"],
            "total_selected": 2,
        }
        sec_md = (
            "# 考研周复盘练习（2026-10-02）\n\n"
            "## 1. 英语难词（1 项）\n\n### 1. obscure\n<!-- kaoyan-item: vocab:obscure -->\n\n`obscure`\n\n"
            "## 2. 专业课（1 项）\n\n### 1. 菲克第一定律\n<!-- kaoyan-item: major:Q1 -->\n\n第一小问\n\n---\n\n第二小问\n\n"
            "---\n\n## 参考答案与历史诊断（作答后再核对）\n\n"
        )
        (wk_dir / "manifest-2026-10-02.json").write_text(json.dumps(sec_m, ensure_ascii=False), encoding="utf-8")
        (wk_dir / "weekly-review-2026-10-02.md").write_text(sec_md, encoding="utf-8")
        assert run_dash(["build", "--config", str(w9_ws / "profile.json"), "--now", "2026-10-06"], no_ptr).returncode == 0
        w9m2 = extract_data((w9_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        sh2 = next(s for s in w9m2["weekly"]["sheets"] if s["suffix"] == "2026-10-02")
        assert sh2["status"] == "valid", sh2
        assert [it["section_item_index"] for it in sh2["practice_items"]] == [1, 1]

        # 5. All 64 enabled_subjects subsets: disabled subject dirs with trap corrupt files NEVER read
        sub_ws = base / "sub64"
        sub_ws.mkdir()
        all_subjs = ["math", "vocab", "reading", "writing", "politics", "major"]
        for s in all_subjs:
            d = sub_ws / "data" / s
            d.mkdir(parents=True)
            # Corrupt/unparseable files would emit warnings if ever opened.
            (d / "记录快照.json").write_text("{bad", encoding="utf-8")
            (d / "vocab.csv").write_bytes(b"\xff\xfe")
            (d / "errors.csv").write_bytes(b"\xff\xfe")
            (d / "records.csv").write_bytes(b"\xff\xfe")
            (d / "questions.csv").write_bytes(b"\xff\xfe")
            (d / "recite-store.json").write_text("{bad", encoding="utf-8")
        prof64 = sub_ws / "profile.json"
        for mask in range(64):
            enabled = [all_subjs[i] for i in range(6) if (mask >> i) & 1]
            prof64.write_text(
                json.dumps(
                    {
                        "enabled_subjects": enabled,
                        "paths": {
                            "math_dir": "./data/math", "vocab_dir": "./data/vocab", "reading_dir": "./data/reading",
                            "writing_dir": "./data/writing", "politics_dir": "./data/politics",
                            "major_store": "./data/major/recite-store.json", "weekly_output_dir": "./weekly-reviews",
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            if mask in (0, 1, 20, 42, 63):
                ri = run_dash(["inspect", "--config", str(prof64), "--now", "2026-10-06", "--format", "json"], no_ptr)
                assert ri.returncode == 0, ri.stderr
                js = json.loads(ri.stdout)
                assert js["enabled_subjects"] == enabled
                assert set(js["counts"].keys()) == set(enabled)
                # Ensure no disabled subject emitted warnings
                for w in js["quality_warnings"]:
                    if "math" not in enabled:
                        assert "数学" not in w
                    if "vocab" not in enabled:
                        assert "难词" not in w
                    if "reading" not in enabled:
                        assert "阅读" not in w
                    if "writing" not in enabled:
                        assert "作文" not in w
                    if "politics" not in enabled:
                        assert "政治" not in w
                    if "major" not in enabled:
                        assert "专业课" not in w
        # Programmatic check over all 64 subsets in-process
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from dashboard_core.config import resolve_config
        from dashboard_core.builder import collect_data
        for mask in range(64):
            enabled = [all_subjs[i] for i in range(6) if (mask >> i) & 1]
            prof64.write_text(
                json.dumps(
                    {
                        "enabled_subjects": enabled,
                        "paths": {
                            "math_dir": "./data/math", "vocab_dir": "./data/vocab", "reading_dir": "./data/reading",
                            "writing_dir": "./data/writing", "politics_dir": "./data/politics",
                            "major_store": "./data/major/recite-store.json", "weekly_output_dir": "./weekly-reviews",
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cfg64 = resolve_config(config_path=str(prof64), now_arg="2026-10-06")
            for s in all_subjs:
                if s not in enabled:
                    assert cfg64["stores"][s] is None
            m64, _ = collect_data(cfg64)
            assert m64["enabled_subjects"] == enabled and set(m64["tables"].keys()) == set(enabled)

        # 6. Explicit bad KAOYAN_PROFILE fails fast without fallback
        r_bad = run_dash(["inspect"], {**no_ptr, "KAOYAN_PROFILE": str(base / "missing.json")})
        assert r_bad.returncode == 2 and "missing.json" in r_bad.stderr

        # 6b. Issue #8-FU2: foreign schema (weekly preview JSON) rejected by --config
        foreign_wk = base / "weekly-preview.json"
        foreign_wk.write_text(json.dumps({"schema": "kaoyan-weekly-review-v3", "exam_profile": {"math": "数学一"}, "sections": {}}, ensure_ascii=False), encoding="utf-8")
        r_fwk = run_dash(["inspect", "--config", str(foreign_wk), "--now", "2026-10-06"], no_ptr)
        assert r_fwk.returncode == 2 and "kaoyan-weekly-review-v3" in r_fwk.stderr, r_fwk.stdout + r_fwk.stderr

        # 6c. Issue #7-FU: ad-hoc complete=true without plan_id does NOT mark today.plan done;
        #     supersedes event inheriting plan_id keeps half-question done=False
        m7f_ws = base / "major7fu"
        seed_full_workspace(m7f_ws)
        m7f_p = m7f_ws / "data/major/recite-store.json"
        m7f_obj = {
            "schema": 1,
            "intervals": [1, 3, 7, 14, 30],
            "questions": {
                "A": {"title": "题A", "chapter": "c", "kind": "简答/论述", "question": "qA", "answer": "aA", "version": 1, "state": "待复习", "changed_on": "2026-10-01"},
            },
            "events": [
                {"id": "adhoc:0", "qid": "A", "version": 1, "date": "2026-10-01", "rating": "熟练", "complete": True, "source": "adhoc"},
            ],
            "plans": {
                "z1": {"plan_id": "z1", "date": "2026-10-01", "minutes": 5, "tasks": [{"id": "A", "title": "题A", "minutes": 5, "whole": True, "version": 1}]},
            },
        }
        m7f_p.write_text(json.dumps(m7f_obj, ensure_ascii=False), encoding="utf-8")
        assert run_dash(["build", "--config", str(m7f_ws / "profile.json"), "--now", "2026-10-01"], no_ptr).returncode == 0
        tp_adhoc = extract_data((m7f_ws / "views/dashboard.html").read_text(encoding="utf-8"))["today"]["plan"]
        assert tp_adhoc[0]["done"] is False and tp_adhoc[0]["has_partial"] is False, tp_adhoc
        # Now add plan event superseded by half-question event inheriting z1
        m7f_obj["events"] = [
            {"id": "b1:0", "qid": "A", "version": 1, "date": "2026-10-01", "rating": "熟练", "complete": True, "plan_id": "z1"},
            {"id": "c1:0", "qid": "A", "version": 1, "date": "2026-10-01", "rating": "熟练", "complete": False, "supersedes": "b1:0", "plan_id": "z1"},
        ]
        m7f_p.write_text(json.dumps(m7f_obj, ensure_ascii=False), encoding="utf-8")
        assert run_dash(["build", "--config", str(m7f_ws / "profile.json"), "--now", "2026-10-01"], no_ptr).returncode == 0
        tp_sup = extract_data((m7f_ws / "views/dashboard.html").read_text(encoding="utf-8"))["today"]["plan"]
        assert tp_sup[0]["done"] is False and tp_sup[0]["has_partial"] is True, tp_sup

        # 6d. Issue #14: --if-stale rebuilds when profile_origin switches between cli and env, reading real output HTML
        o14_html = ws / "views" / "dashboard.html"
        assert run_dash(["build", "--config", str(prof_path), "--now", "2026-10-06"], no_ptr).returncode == 0
        assert extract_data(o14_html.read_text(encoding="utf-8"))["profile_origin"] == "cli"
        r_env = run_dash(["build", "--if-stale", "--now", "2026-10-06"], {**no_ptr, "KAOYAN_PROFILE": str(prof_path)})
        assert r_env.returncode == 0 and r_env.stdout.startswith("BUILT:"), r_env.stdout + r_env.stderr
        assert extract_data(o14_html.read_text(encoding="utf-8"))["profile_origin"] == "env"
        r_env_same = run_dash(["build", "--if-stale", "--now", "2026-10-06"], {**no_ptr, "KAOYAN_PROFILE": str(prof_path)})
        assert r_env_same.returncode == 0 and r_env_same.stdout.startswith("UP_TO_DATE:"), r_env_same.stdout + r_env_same.stderr
        r_cli_back = run_dash(["build", "--config", str(prof_path), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_cli_back.returncode == 0 and r_cli_back.stdout.startswith("BUILT:"), r_cli_back.stdout + r_cli_back.stderr
        assert extract_data(o14_html.read_text(encoding="utf-8"))["profile_origin"] == "cli"

        # 7. Standalone skill copy in path with spaces & Chinese characters
        iso = base / "独立 看板"
        shutil.copytree(SKILL_DIR, iso)
        r_iso = run_dash(["build", "--config", str(ws / "profile.json"), "--output", str(base / "独立 输出" / "dashboard.html"), "--now", "2026-10-06"], no_ptr, script=iso / "scripts/dashboard.py")
        assert r_iso.returncode == 0 and (base / "独立 输出" / "dashboard.html").is_file(), r_iso.stdout + r_iso.stderr

        # 8. P0 HTML comment XSS + template placeholder hijacking via dashboard.title
        xss_ws = base / "xss-title"
        seed_full_workspace(xss_ws)
        xss_prof_p = xss_ws / "profile.json"
        xss_prof = json.loads(xss_prof_p.read_text(encoding="utf-8"))
        evil_title = "恶标题 --> <script>alert(9)</script> <!--DATA--> /*KATEX_JS*/"
        xss_prof["dashboard"]["title"] = evil_title
        xss_prof_p.write_text(json.dumps(xss_prof, ensure_ascii=False), encoding="utf-8")
        r_xss = run_dash(["build", "--config", str(xss_prof_p), "--now", "2026-10-06"], no_ptr)
        assert r_xss.returncode == 0 and r_xss.stdout.startswith("BUILT:"), r_xss.stdout + r_xss.stderr
        xss_html = (xss_ws / "views/dashboard.html").read_text(encoding="utf-8")
        assert "--> <script>" not in xss_html, "HTML comment breakout via dashboard.title!"
        meta_m = re.search(r"<!-- KAOYAN-DASHBOARD-META: (\{.*?\}) -->", xss_html, re.S)
        assert meta_m, "missing META comment"
        assert json.loads(meta_m.group(1))["workspace_name"] == evil_title
        xss_model = extract_data(xss_html)
        assert xss_model["workspace_name"] == evil_title
        assert xss_html.count("window.DATA = ") == 1, "<!--DATA--> placeholder hijacked!"
        r_xss_stale = run_dash(["build", "--config", str(xss_prof_p), "--if-stale", "--now", "2026-10-06"], no_ptr)
        assert r_xss_stale.returncode == 0 and r_xss_stale.stdout.startswith("UP_TO_DATE:"), r_xss_stale.stdout + r_xss_stale.stderr

        # 9. P1 Config dashboard.output path containment + directory output rejection + stale-lock recovery
        out_ws = base / "out-contain"
        seed_full_workspace(out_ws)
        out_prof_p = out_ws / "profile.json"
        out_prof = json.loads(out_prof_p.read_text(encoding="utf-8"))
        out_prof["dashboard"]["output"] = "../outside.html"
        out_prof_p.write_text(json.dumps(out_prof, ensure_ascii=False), encoding="utf-8")
        r_escape = run_dash(["build", "--config", str(out_prof_p), "--now", "2026-10-06"], no_ptr)
        assert r_escape.returncode == 2 and not (base / "outside.html").exists(), r_escape.stdout + r_escape.stderr
        # Explicit CLI --output may still target outside workspace
        cli_out = base / "explicit-outside.html"
        r_cli_out = run_dash(["build", "--config", str(out_prof_p), "--output", str(cli_out), "--now", "2026-10-06"], no_ptr)
        assert r_cli_out.returncode == 0 and cli_out.is_file(), r_cli_out.stdout + r_cli_out.stderr
        # Directory output fails fast with code 2
        dir_target = base / "dir-output"
        dir_target.mkdir()
        r_dir = run_dash(["build", "--config", str(out_prof_p), "--output", str(dir_target), "--now", "2026-10-06"], no_ptr)
        assert r_dir.returncode == 2, r_dir.stdout + r_dir.stderr
        # Stale lock (dead PID) is reclaimed cleanly
        out_prof["dashboard"]["output"] = "./views/dashboard.html"
        out_prof_p.write_text(json.dumps(out_prof, ensure_ascii=False), encoding="utf-8")
        (out_ws / "views").mkdir(parents=True, exist_ok=True)
        (out_ws / "views" / ".dashboard.lock").write_text('{"pid": 99999999, "created": 1}\n', encoding="utf-8")
        r_reclaim = run_dash(["build", "--config", str(out_prof_p), "--now", "2026-10-06"], no_ptr)
        assert r_reclaim.returncode == 0 and (out_ws / "views/dashboard.html").is_file(), r_reclaim.stdout + r_reclaim.stderr

        # 10. P1 Integrations privacy (target_ref / credential_ref never in HTML)
        priv_ws = base / "priv-int"
        seed_full_workspace(priv_ws)
        priv_prof_p = priv_ws / "profile.json"
        priv_prof = json.loads(priv_prof_p.read_text(encoding="utf-8"))
        priv_prof["integrations"] = {
            "notion": {
                "enabled": True,
                "mode": "mirror",
                "subjects": ["math"],
                "target_ref": "PRIVATE_TARGET_REF_SECRET_987",
                "credential_ref": "env:PRIVATE_CRED_REF_654",
            }
        }
        priv_prof_p.write_text(json.dumps(priv_prof, ensure_ascii=False), encoding="utf-8")
        r_priv = run_dash(["build", "--config", str(priv_prof_p), "--now", "2026-10-06"], no_ptr)
        assert r_priv.returncode == 0, r_priv.stdout + r_priv.stderr
        priv_html = (priv_ws / "views/dashboard.html").read_text(encoding="utf-8")
        assert "PRIVATE_TARGET_REF_SECRET_987" not in priv_html
        assert "PRIVATE_CRED_REF_654" not in priv_html
        priv_m = extract_data(priv_html)
        n_int = next(x for x in priv_m["integrations"] if x["name"] == "notion")
        assert n_int["has_target_ref"] is True and n_int["has_credential_ref"] is True and n_int["status"] == "configured"
        assert "target_ref" not in n_int

        # 11. P1 Timezone UTC / Asia/Taipei / UTC+8 without --now + strict --now & exam_date + strict profile field types
        tz_ws = base / "tz-test"
        seed_full_workspace(tz_ws)
        tz_prof_p = tz_ws / "profile.json"
        tz_prof = json.loads(tz_prof_p.read_text(encoding="utf-8"))
        for tz_val in ("UTC", "Asia/Taipei", "Etc/GMT-8", "UTC+8"):
            tz_prof["timezone"] = tz_val
            tz_prof["exam_profile"]["exam_date"] = "2026-12-19garbage"
            tz_prof_p.write_text(json.dumps(tz_prof, ensure_ascii=False), encoding="utf-8")
            r_tz = run_dash(["inspect", "--config", str(tz_prof_p), "--format", "json"], no_ptr)
            assert r_tz.returncode == 0, f"tz={tz_val} failed: {r_tz.stderr}"
        # Garbage --now rejected
        r_bad_now = run_dash(["inspect", "--config", str(tz_prof_p), "--now", "2026-10-06xyz"], no_ptr)
        assert r_bad_now.returncode == 2, r_bad_now.stdout + r_bad_now.stderr
        # Garbage exam_date does not truncate to valid date
        r_ex = run_dash(["build", "--config", str(tz_prof_p), "--now", "2026-10-06"], no_ptr)
        assert r_ex.returncode == 0
        m_ex = extract_data((tz_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        assert m_ex["exam_profile"]["exam_date"] is None and m_ex["days_left"] is None
        # Malformed profile dict/list types rejected cleanly with ConfigError (rc=2)
        bad_types_prof = base / "bad-types-profile.json"
        bad_types_prof.write_text(json.dumps({"schema": "kaoyan-skills-profile-v1", "paths": []}), encoding="utf-8")
        r_bt = run_dash(["inspect", "--config", str(bad_types_prof), "--now", "2026-10-06"], no_ptr)
        assert r_bt.returncode == 2, r_bt.stdout + r_bt.stderr

        # 12. P1 Non-dict JSON graceful degradation + NaN/Infinity rejection + translation score_low/high
        deg_ws = base / "degrade"
        seed_full_workspace(deg_ws)
        orig_math_snap = (deg_ws / "data/math/记录快照.json").read_text(encoding="utf-8")
        (deg_ws / "data/math/记录快照.json").write_text("[]", encoding="utf-8")
        (deg_ws / "data/math/真题估分.csv").write_text(
            "年份,卷种,估分下限,估分上限,口径,批改日期,依据\n"
            "2024,数学一,NaN,120,估分,2026-10-05,坏值\n"
            "2023,数学一,100,Infinity,估分,2026-10-04,坏值\n"
            "2022,数学一,140,120,估分,2026-10-03,倒挂\n"
            "2021,数学一,-5,180,估分,2026-10-02,越界\n"
            "2020,数学一,110,120,估分,2026-10-01,正常\n",
            encoding="utf-8",
        )
        (deg_ws / "data/major/recite-store.json").write_text("[]", encoding="utf-8")
        (deg_ws / "weekly-reviews/manifest-2026-10-05.json").write_text("[]", encoding="utf-8")
        # Also test non-dict section_labels in a manifest
        bad_sl_m = json.loads((deg_ws / "weekly-reviews/manifest-2026-10-01-090000.json").read_text(encoding="utf-8"))
        bad_sl_m["section_labels"] = ["not-a-dict"]
        (deg_ws / "weekly-reviews/manifest-2026-10-01-090000.json").write_text(json.dumps(bad_sl_m, ensure_ascii=False), encoding="utf-8")
        # Reading NaN + valid translation range + non-新题型 error_group parity
        (deg_ws / "data/reading/attempts.csv").write_text(
            "attempt_id,exam,year,module,unit,variant,date,time_minutes,score_actual,score_low,score_high,review_page\n"
            "a-nan,en1,2024,阅读,Text 1,,2026-10-03,15,NaN,,,\n"
            "a-inf,en1,2024,阅读,Text 2,,2026-10-03,15,Infinity,,,\n"
            "a-tr,en1,2024,翻译,翻译,,2026-10-04,20,,6.5,8.0,\n"
            "a-new,en2,2024,新题型,新题型,多项对应,2026-10-04,18,4,,,\n",
            encoding="utf-8",
        )
        (deg_ws / "data/reading/errors.csv").write_text(
            "attempt_id,exam,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group\n"
            "a-nan,en1,2024,阅读,Text 1,,21,细节题,定位,漏看,做错,,回原文,2026-10-03,未重做,,g-same\n"
            "a-nan,en1,2024,阅读,Text 1,,22,细节题,定位,漏看,做错,,回原文,2026-10-03,未重做,,g-same\n"
            "a-new,en2,2024,新题型,新题型,多项对应,41,匹配题,定位,错位,做错,,核人名,2026-10-04,未重做,,g-shift\n"
            "a-new,en2,2024,新题型,新题型,多项对应,42,匹配题,定位,错位,做错,,核人名,2026-10-04,未重做,,g-shift\n",
            encoding="utf-8",
        )
        r_deg = run_dash(["build", "--config", str(deg_ws / "profile.json"), "--now", "2026-10-06"], no_ptr)
        assert r_deg.returncode == 0, r_deg.stdout + r_deg.stderr
        m_deg = extract_data((deg_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        assert m_deg["subject_status"]["math"] == "unavailable"
        assert m_deg["subject_status"]["major"] == "unavailable"
        assert any("数学 记录快照.json 根对象必须是 JSON 字典" in w for w in m_deg["quality_warnings"])
        assert any("专业课台账根对象必须是 JSON 字典" in w for w in m_deg["quality_warnings"])
        assert any("非法 score_actual" in w for w in m_deg["quality_warnings"])
        # Restore valid math snapshot to verify math score NaN/Infinity/range filtering with valid snapshot
        (deg_ws / "data/math/记录快照.json").write_text(orig_math_snap, encoding="utf-8")
        r_deg2 = run_dash(["build", "--config", str(deg_ws / "profile.json"), "--now", "2026-10-06"], no_ptr)
        assert r_deg2.returncode == 0, r_deg2.stdout + r_deg2.stderr
        m_deg2 = extract_data((deg_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        assert any("非法或越界数值" in w for w in m_deg2["quality_warnings"])
        math_trend = next(s for s in m_deg2["trends"]["subjects"] if s["subject"] == "math")
        assert len(math_trend["scores"]) == 1 and math_trend["scores"][0]["year"] == "2020"
        # Reading: 2 items in 阅读 with same error_group count as 2 events + 2 items in 新题型 with same error_group count as 1 event => 4 items / 3 events!
        rc_deg = next(c for c in m_deg["cards"] if c["subject"] == "reading")
        assert "4 条明细 / 3 个事件" in rc_deg["lines"][0]["v"], rc_deg
        r_trend = next(s for s in m_deg["trends"]["subjects"] if s["subject"] == "reading")
        assert any(sc.get("score_low") == 6.5 and sc.get("score_high") == 8.0 for sc in r_trend["scores"]), r_trend["scores"]
        # Legacy reading CSV header warns cleanly
        (deg_ws / "data/reading/errors.csv").write_text(
            "year,text,question,qtype,cause,result,lesson,date,redo_status,review_page\n"
            "2023,Text 1,21,细节,定位,做错,教训,2026-10-01,未重做,\n",
            encoding="utf-8",
        )
        r_leg = run_dash(["inspect", "--config", str(deg_ws / "profile.json"), "--now", "2026-10-06", "--format", "json"], no_ptr)
        assert r_leg.returncode == 0
        j_leg = json.loads(r_leg.stdout)
        assert any("表头不符合当前规范" in w for w in j_leg["quality_warnings"]), j_leg["quality_warnings"]

        # 13. P1 Parity: vocab ("无" excluded, dedup, legacy 回炉 phase, no first_logs), writing (dedup issues, exam col, date-ordered latest),
        #     math date-ordered latest score, politics legacy source_kind, major custom .lock, weekly plan excluded with paired .md, weekly heatmap active day
        par_ws = base / "parity"
        seed_full_workspace(par_ws)
        # Math out-of-order scores: 2026-10-05 comes BEFORE 2026-10-01 in CSV
        (par_ws / "data/math/真题估分.csv").write_text(
            "年份,卷种,估分下限,估分上限,口径,批改日期,依据\n"
            "2025,数学一,130,138,估分,2026-10-05,较新\n"
            "2023,数学一,95,105,估分,2026-10-01,较旧\n",
            encoding="utf-8",
        )
        # Vocab: duplicate error_type + "无" + blank phase with quiz_type="回炉"
        (par_ws / "data/vocab/vocab.csv").write_text(
            "word,meaning,pos,level,error_types,source,mnemonic,example,next_review,review_count,added_date,updated_date\n"
            "obscure,晦涩的,adj.,新词,熟词僻义|熟词僻义|无,2024-T1,,,2026-10-05,0,2026-10-01,2026-10-05\n"
            "resilient,有韧性的,adj.,已熟练,无,2024-T3,,,2026-10-20,3,2026-10-01,2026-10-03\n",
            encoding="utf-8",
        )
        (par_ws / "data/vocab/review_log.csv").write_text(
            "timestamp,session_id,word,quiz_type,phase,result,user_answer,expected,error_type\n"
            "2026-10-04T09:00:00,s1,obscure,meaning,,uncertain,?,晦涩的,熟词僻义\n"
            "2026-10-04T09:10:00,s1,obscure,回炉,,mastered,晦涩的,晦涩的,\n",
            encoding="utf-8",
        )
        # Writing: out-of-order dates, duplicate issue tags, optional exam col
        (par_ws / "data/writing/records.csv").write_text(
            "date,exam,year,part,template,words,score,issues,focus,note,source\n"
            "2026-10-05,英语一,2025,B,5,180,14/15,拼写;拼写,最新写作重点,,\n"
            "2026-10-01,en2,2022,A,1,105,10/15,格式署名,旧写作重点,,\n",
            encoding="utf-8",
        )
        # Politics: blank source_kind with source="肖1000"
        (par_ws / "data/politics/data/questions.csv").write_text(
            "question_id,source_version,source,subject,source_chapter,qtype,question_no,mapped_unit,confirmed_concept,root_cause,performance,my_answer,correct_answer,lesson,first_seen,last_seen,attempt_count,wrong_count,redo_status,last_redo_date,evidence_paths,source_kind,paper_no,question_text,analysis,event_context\n"
            "2027|肖1000|马原|第一章|单选|1,2027,肖1000,马原,第一章,单选,1,导论,矛盾观,概念混淆,单选误选,A,B,教训,2026-10-02,2026-10-02,1,1,未重做,,p.jpg,,,题干,,\n",
            encoding="utf-8",
        )
        # Major: custom non-.json store filename + matching .lock
        custom_mj = par_ws / "data/major/recite.store"
        custom_mj.write_text((par_ws / "data/major/recite-store.json").read_text(encoding="utf-8"), encoding="utf-8")
        (par_ws / "data/major/recite.store.lock").write_text("lock", encoding="utf-8")
        par_prof_p = par_ws / "profile.json"
        par_prof = json.loads(par_prof_p.read_text(encoding="utf-8"))
        par_prof["paths"]["major_store"] = "./data/major/recite.store"
        par_prof_p.write_text(json.dumps(par_prof, ensure_ascii=False), encoding="utf-8")
        # Weekly: paired artifact_kind="plan" must NEVER enter cooldown or heatmap; valid sheet on unique date 2026-09-20 MUST appear in heatmap!
        plan_m = {
            "schema": "kaoyan-weekly-review-v3",
            "artifact_kind": "plan",
            "generated_date": "2026-10-05",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"vocab": "英语难词"},
            "sections": {"vocab": [{"uid": "vocab:plan_only", "title": "plan_only", "prompt": "`plan_only`", "answer_note": "答"}]},
            "selected_ids": ["vocab:plan_only"],
            "total_selected": 1,
        }
        (par_ws / "weekly-reviews/manifest-2026-10-05.json").write_text(json.dumps(plan_m, ensure_ascii=False), encoding="utf-8")
        (par_ws / "weekly-reviews/weekly-review-2026-10-05.md").write_text(
            "# 考研周复盘练习（2026-10-05）\n\n## 1. 英语难词（1 项）\n\n### 1. plan_only\n<!-- kaoyan-item: vocab:plan_only -->\n\n`plan_only`\n\n---\n\n## 参考答案与历史诊断（作答后再核对）\n\n",
            encoding="utf-8",
        )
        wk_heat_m = {
            "schema": "kaoyan-weekly-review-v3",
            "artifact_kind": "build",
            "generated_date": "2026-09-20",
            "cooldown_days": 14,
            "skipped_in_cooldown": 0,
            "section_labels": {"vocab": "英语难词"},
            "sections": {"vocab": [{"uid": "vocab:old_sheet", "title": "old_sheet", "prompt": "`old_sheet`", "answer_note": "答"}]},
            "selected_ids": ["vocab:old_sheet"],
            "total_selected": 1,
        }
        (par_ws / "weekly-reviews/manifest-2026-09-20.json").write_text(json.dumps(wk_heat_m, ensure_ascii=False), encoding="utf-8")
        (par_ws / "weekly-reviews/weekly-review-2026-09-20.md").write_text(
            "# 考研周复盘练习（2026-09-20）\n\n## 1. 英语难词（1 项）\n\n### 1. old_sheet\n<!-- kaoyan-item: vocab:old_sheet -->\n\n`old_sheet`\n\n---\n\n## 参考答案与历史诊断（作答后再核对）\n\n",
            encoding="utf-8",
        )
        r_par = run_dash(["build", "--config", str(par_prof_p), "--now", "2026-10-06"], no_ptr)
        assert r_par.returncode == 0, r_par.stdout + r_par.stderr
        m_par = extract_data((par_ws / "views/dashboard.html").read_text(encoding="utf-8"))
        # Math latest score by date => 2025 130–138
        mc_par = next(c for c in m_par["cards"] if c["subject"] == "math")
        assert "2025" in mc_par["lines"][2]["v"] and "130–138" in mc_par["lines"][2]["v"], mc_par
        # Vocab: "无" excluded, deduped, legacy 回炉 => repair=1 & first=1, no first_logs
        vc_par = next(c for c in m_par["cards"] if c["subject"] == "vocab")
        assert "1/1 次（回炉另计 1 次）" in vc_par["lines"][2]["v"], vc_par
        v_bars = m_par["weaknesses"]["vocab"]["groups"][0]["bars"]
        assert all(b["label"] != "无" and b["ratio"] <= 1.0 for b in v_bars), v_bars
        assert all("first_logs" not in it for it in m_par["tables"]["vocab"])
        # Writing: date-ordered latest score (14) & focus ("最新写作重点"), dedup issues <= 1.0, exam parsed
        wc_par = next(c for c in m_par["cards"] if c["subject"] == "writing")
        assert "14" in wc_par["lines"][1]["v"] and wc_par["lines"][2]["v"] == "最新写作重点", wc_par
        w_bars = m_par["weaknesses"]["writing"]["groups"][0]["bars"]
        assert all(b["ratio"] <= 1.0 for b in w_bars), w_bars
        assert m_par["tables"]["writing"][0]["exam"] == "en1" and m_par["tables"]["writing"][0]["exam_label"] == "英语一"
        # Politics: legacy source_kind inferred as 肖1000
        assert m_par["tables"]["politics"][0]["source_kind"] == "肖1000"
        # Major: custom filename lock detected
        assert any(".lock" in w for w in m_par["quality_warnings"]), m_par["quality_warnings"]
        # Weekly: plan excluded from cooldown & valid sheets even with paired .md; 2026-09-20 weekly sheet in heatmap
        assert all(c["uid"] != "vocab:plan_only" for c in m_par["weekly"]["cooldown"])
        plan_sh = next(s for s in m_par["weekly"]["sheets"] if s["suffix"] == "2026-10-05")
        assert plan_sh["status"] == "warning" and plan_sh["practice_items"] == []
        heat_cell = next(c for c in m_par["trends"]["activity"]["heatmap"] if c["date"] == "2026-09-20")
        assert heat_cell["count"] == 1 and "weekly" in heat_cell["subjects"], heat_cell
        # Weekly CLI handoff command points to real repo path
        wk_cmd = next(c for c in m_par["resources"]["commands"] if c["subject"] == "weekly")
        assert "skills/kaoyan-weekly-review/scripts/weekly_review.py plan" in wk_cmd["cmd"]

        # 14. Node JS syntax + runtime DOM behavioral probe (when node is on PATH)
        node_bin = shutil.which("node")
        if node_bin:
            probe_html = (ws / "views/dashboard.html").read_text(encoding="utf-8")
            scripts = [m.group(1) for m in re.finditer(r"<script(?:\s[^>]*)?>(.*?)</script>", probe_html, re.S | re.I)]
            app_js = scripts[-1]
            app_js_path = base / "app.js"
            app_js_path.write_text(app_js, encoding="utf-8")
            rc_syn = subprocess.run([node_bin, "--check", str(app_js_path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            assert rc_syn.returncode == 0, f"Node syntax check failed: {rc_syn.stderr}"

            # Build data with 45 math items + escaped dollar + bold-wrapped math + rich markdown for runtime DOM test
            rt_data = extract_data(probe_html)
            rt_data["tables"]["math"][0]["body_md"] = (
                "价格 \\$100 到 \\$200，不是公式。\n\n"
                "**设 $x > 0$ 时**，有 *斜体 $y$*。\n\n"
                "---\n\n"
                "##### 五级标题\n\n"
                "1. 第一项\n"
                "  - 嵌套子项\n"
                "2. 第二项\n\n"
                "| 列A | 列B |\n| --- | --- |\n| 值1 | $a+b$ |\n"
            )
            for extra_i in range(42):
                rt_data["tables"]["math"].append(
                    {
                        "id": f"math-extra-{extra_i}",
                        "subject": "math",
                        "title": f"批量题 {extra_i}",
                        "qno": f"90{extra_i}",
                        "exam": "数学一",
                        "module": "高等数学",
                        "chapter": "极限",
                        "status": "B｜基本掌握但不稳定",
                        "date": "2026-10-01",
                        "body_md": "",
                        "stem_md": "",
                    }
                )
            rt_data_path = base / "rt_data.json"
            rt_data_path.write_text(json.dumps(rt_data, ensure_ascii=False), encoding="utf-8")

            harness_js = r"""
const fs = require("fs");
const vm = require("vm");
const appJs = fs.readFileSync(process.argv[2], "utf8");
const dataObj = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));

function runWithData(initialData, rawTickStorage) {
  class MockNode {
    constructor(tag) {
      this.tagName = tag ? tag.toUpperCase() : "#TEXT";
      this.childNodes = [];
      this.attrs = {};
      this.listeners = {};
      this.style = {};
      this.dataset = {};
      this.hidden = false;
      this.disabled = false;
      this.checked = false;
      this.selected = false;
      this.value = "";
      this.className = "";
      this.id = "";
      this.parentElement = null;
      this.offsetLeft = 0;
      this.offsetWidth = 60;
      this.offsetParent = {};
      this._text = "";
    }
    get children() { return this.childNodes.filter((c) => c.tagName !== "#TEXT"); }
    get lastElementChild() { const ch = this.children; return ch.length ? ch[ch.length - 1] : null; }
    get textContent() {
      if (this.tagName === "#TEXT") return this._text;
      return this.childNodes.map((c) => c.textContent).join("");
    }
    set textContent(v) {
      if (this.tagName === "#TEXT") { this._text = String(v); return; }
      this.childNodes = [];
      if (v !== "" && v !== null && v !== undefined) {
        const t = new MockNode(null);
        t._text = String(v);
        this.appendChild(t);
      }
    }
    appendChild(child) {
      child.parentElement = this;
      this.childNodes.push(child);
      return child;
    }
    replaceChildren(...nodes) {
      this.childNodes = [];
      for (const n of nodes) this.appendChild(n);
    }
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === "id") this.id = String(v);
      if (k === "class") this.className = String(v);
      if (k === "value") this.value = String(v);
    }
    getAttribute(k) {
      if (k === "id") return this.id || null;
      if (k === "class") return this.className || null;
      return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
    }
    addEventListener(ev, fn) {
      (this.listeners[ev] = this.listeners[ev] || []).push(fn);
    }
    dispatchEvent(evObj) {
      const fns = this.listeners[evObj.type] || [];
      for (const fn of fns) fn(evObj);
    }
    click() { this.dispatchEvent({ type: "click", target: this, preventDefault() {} }); }
    focus() { doc.activeElement = this; }
    remove() {}
    scrollIntoView() {}
    contains(other) {
      if (this === other) return true;
      for (const c of this.childNodes) if (c.contains && c.contains(other)) return true;
      return false;
    }
    matches(sel) {
      const parts = sel.split(",").map((s) => s.trim()).filter(Boolean);
      return parts.some((p) => {
        if (p.startsWith("#")) return this.id === p.slice(1);
        const attrM = p.match(/^([a-z0-9_-]*)\[([a-z0-9_-]+)(?:="([^"]*)")?\]$/i);
        if (attrM) {
          const [, tg, ak, av] = attrM;
          if (tg && this.tagName !== tg.toUpperCase()) return false;
          const got = this.getAttribute(ak);
          return av === undefined ? got !== null : got === av;
        }
        const clsM = p.match(/^([a-z0-9_-]*)\.([a-z0-9_-]+)$/i);
        if (clsM) {
          const [, tg, cl] = clsM;
          if (tg && this.tagName !== tg.toUpperCase()) return false;
          return this.className.split(/\s+/).includes(cl);
        }
        return this.tagName === p.toUpperCase();
      });
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children) {
          if (c.matches(sel)) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  const byId = {};
  const mk = (tag, id, attrs = {}) => {
    const el = new MockNode(tag);
    if (id) { el.setAttribute("id", id); byId[id] = el; }
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    return el;
  };
  const root = mk("html");
  const body = mk("body");
  root.appendChild(body);

  const nav = mk("nav", "nav");
  nav.appendChild(mk("span", "nav-pill"));
  for (const v of ["today", "lib", "trend", "weak", "res"]) {
    nav.appendChild(mk("button", "tab-" + v, { "data-view": v, role: "tab", "aria-controls": "v-" + v }));
  }
  body.appendChild(nav);
  for (const id of ["ws-sub", "dchip", "open-search", "theme-btn", "banner", "v-today", "v-lib", "v-trend", "v-weak", "v-res", "foot", "drawer-bg", "toast"]) {
    const el = mk(id.startsWith("v-") ? "section" : "div", id);
    if (["dchip", "banner", "v-lib", "v-trend", "v-weak", "v-res", "drawer-bg", "toast"].includes(id)) el.hidden = true;
    body.appendChild(el);
  }
  const drawer = mk("aside", "drawer");
  drawer.hidden = true;
  for (const id of ["d-badges", "d-title", "d-prev", "d-next", "d-raw", "d-close", "d-body"]) {
    drawer.appendChild(mk(id.startsWith("d-") && !["d-badges", "d-title", "d-body"].includes(id) ? "button" : "div", id));
  }
  body.appendChild(drawer);
  const palWrap = mk("div", "pal-wrap");
  palWrap.hidden = true;
  const palInp = mk("input", "pal-input");
  const palList = mk("ul", "pal-list");
  palWrap.appendChild(palInp);
  palWrap.appendChild(palList);
  body.appendChild(palWrap);

  const docListeners = {};
  const doc = {
    documentElement: root,
    body,
    activeElement: byId["open-search"],
    getElementById: (id) => byId[id] || null,
    querySelector: (sel) => {
      const m = sel.match(/^#nav button\[data-view="([^"]+)"\]$/);
      if (m) return byId["tab-" + m[1]] || null;
      return root.querySelector(sel);
    },
    querySelectorAll: (sel) => {
      if (sel === "#nav button[data-view]") return ["today", "lib", "trend", "weak", "res"].map((v) => byId["tab-" + v]);
      return root.querySelectorAll(sel);
    },
    createElement: (tag) => new MockNode(tag),
    createElementNS: (_ns, tag) => new MockNode(tag),
    createTextNode: (t) => { const n = new MockNode(null); n._text = String(t); return n; },
    addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
    dispatchKey: (ev) => {
      const full = Object.assign({ type: "keydown", target: doc.activeElement || body, preventDefault() {} }, ev);
      for (const fn of (docListeners.keydown || [])) fn(full);
    },
  };

  const storage = {};
  if (rawTickStorage !== undefined) {
    storage["kaoyan-dash-ticks-" + ((initialData && initialData.as_of) || "today")] = rawTickStorage;
  }
  const katexCalls = [];
  const win = {
    DATA: initialData,
    katex: {
      render(expr, node) {
        katexCalls.push(expr);
        node.textContent = "KATEX(" + expr + ")";
      },
    },
    addEventListener() {},
    matchMedia: () => ({ matches: false }),
  };

  const ctx = vm.createContext({
    window: win,
    document: doc,
    Node: MockNode,
    location: { hash: "" },
    history: { replaceState() {} },
    localStorage: {
      getItem: (k) => (Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null),
      setItem: (k, v) => { storage[k] = String(v); },
    },
    navigator: {},
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout() {},
    Intl,
    Date,
    Math,
    JSON,
    Set,
    Array,
    Object,
    String,
    Number,
    Boolean,
    RegExp,
    console,
  });
  vm.runInContext(appJs, ctx);
  return { byId, doc, katexCalls, storage };
}

// Test A: Full data + localStorage "null" ticks + shortcuts + palette + markdown/math
const envA = runWithData(dataObj, "null");
if (envA.byId["v-today"].hidden) throw new Error("today view should be visible initially");

// Shift+/ must NOT open search palette
envA.doc.dispatchKey({ code: "Slash", key: "?", shiftKey: true });
if (!envA.byId["pal-wrap"].hidden) throw new Error("Shift+/ opened search palette!");

// Plain / opens search palette; empty query must include balanced subjects (not all math)
envA.doc.dispatchKey({ code: "Slash", key: "/", shiftKey: false });
if (envA.byId["pal-wrap"].hidden) throw new Error("Slash did not open search palette!");
const initChips = envA.byId["pal-list"].querySelectorAll("span.chip").map((el) => el.textContent);
const uniqueKinds = new Set(initChips);
if (uniqueKinds.size < 3) throw new Error("Empty palette starved non-math subjects: " + [...uniqueKinds].join(","));

// Search palette finds weekly sheet by filename AND item by qno="17"
envA.byId["pal-input"].value = "weekly-review-2026-10-01";
envA.byId["pal-input"].dispatchEvent({ type: "input", target: envA.byId["pal-input"] });
const wkHits = envA.byId["pal-list"].querySelectorAll("button.pal-item");
if (!wkHits.length || !wkHits[0].textContent.includes("周复盘")) throw new Error("Palette did not index weekly sheets!");

envA.byId["pal-input"].value = "17";
envA.byId["pal-input"].dispatchEvent({ type: "input", target: envA.byId["pal-input"] });
const qnoHits = envA.byId["pal-list"].querySelectorAll("button.pal-item");
if (!qnoHits.some((b) => b.textContent.includes("已掌握泊松题"))) throw new Error("Palette did not search qno!");

// Escape closes palette and restores focus to open-search
envA.doc.dispatchKey({ code: "Escape", key: "Escape" });
if (!envA.byId["pal-wrap"].hidden) throw new Error("Escape did not close palette!");
if (envA.doc.activeElement !== envA.byId["open-search"]) throw new Error("Palette did not restore focus!");

// Switch to Library via 'L', open first math row (contains \$100, **设 $x > 0$ 时**, table, hr, h5, ol)
envA.doc.dispatchKey({ code: "KeyL", key: "l" });
if (envA.byId["v-lib"].hidden) throw new Error("KeyL did not open library!");
const rows = envA.byId["v-lib"].querySelectorAll("tr");
const targetRow = rows.find((r) => r.textContent.includes("极限题A"));
if (!targetRow) throw new Error("Could not find 极限题A row!");
if (targetRow.getAttribute("tabindex") !== "0") throw new Error("Library row missing tabindex=0!");
targetRow.click();
if (envA.byId["drawer"].hidden) throw new Error("Drawer did not open!");

// Verify escaped \$100 到 \$200 was NOT rendered as KaTeX, while bold-wrapped $x > 0$ WAS rendered inside <strong>
if (envA.katexCalls.some((e) => e.includes("100"))) throw new Error("Escaped \\$100 was wrongly parsed as LaTeX: " + JSON.stringify(envA.katexCalls));
if (!envA.katexCalls.includes("x > 0")) throw new Error("Bold-wrapped $x > 0$ not parsed as LaTeX: " + JSON.stringify(envA.katexCalls));
const strongs = envA.byId["d-body"].querySelectorAll("strong");
if (!strongs.some((st) => st.textContent.includes("KATEX(x > 0)"))) throw new Error("Math not nested inside <strong>!");
if (!envA.byId["d-body"].querySelector("h5")) throw new Error("Missing <h5>!");
if (!envA.byId["d-body"].querySelector("hr")) throw new Error("Missing <hr>!");
if (!envA.byId["d-body"].querySelector("ol")) throw new Error("Missing <ol>!");
if (!envA.byId["d-body"].querySelector("table")) throw new Error("Missing markdown <table>!");

// Shortcuts J/Q/Slash must be ignored while drawer is open!
envA.doc.dispatchKey({ code: "KeyJ", key: "j" });
envA.doc.dispatchKey({ code: "Slash", key: "/" });
if (envA.byId["v-lib"].hidden || !envA.byId["v-today"].hidden) throw new Error("KeyJ switched view behind open drawer!");
if (!envA.byId["pal-wrap"].hidden) throw new Error("Slash opened palette behind open drawer!");
envA.doc.dispatchKey({ code: "Escape", key: "Escape" });
if (!envA.byId["drawer"].hidden) throw new Error("Escape did not close drawer!");

// Test B: Empty window.DATA = {} boots cleanly across all 5 views
const envB = runWithData({}, "null");
for (const v of ["today", "lib", "trend", "weak", "res"]) {
  envB.byId["tab-" + v].click();
}
console.log("NODE_DOM_PROBE_OK");
"""
            harness_path = base / "probe.js"
            harness_path.write_text(harness_js, encoding="utf-8")
            rn = subprocess.run(
                [node_bin, str(harness_path), str(app_js_path), str(rt_data_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            assert rn.returncode == 0 and "NODE_DOM_PROBE_OK" in rn.stdout, f"Node DOM probe failed:\nSTDOUT: {rn.stdout}\nSTDERR: {rn.stderr}"

    print("PASS: kaoyan-dashboard (read-only/64-subsets/zero-CDN/KaTeX-inline/XSS/if-stale/cooldown/standalone/overwrite-guard/parity/node-dom)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
