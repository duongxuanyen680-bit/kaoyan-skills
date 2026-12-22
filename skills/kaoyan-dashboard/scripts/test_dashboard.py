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
    raw = m.group(1).replace("<\\/", "</").replace("<\\!--", "<!--")
    return json.loads(raw)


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

    # Weekly review: valid exact-suffix pair generated 2026-10-01 (cooldown 14 => active on 2026-10-15, released 2026-10-16)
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
        assert out_html.is_file() and (ws / "views" / "stamp.js").is_file()
        html = out_html.read_text(encoding="utf-8")
        assert not out_html.read_bytes().startswith(b"\xef\xbb\xbf")
        assert "data:font/woff2;base64," in html, "KaTeX WOFF2 fonts not inlined!"
        assert "window.katex" in html or "katex" in html
        assert not re.search(r"https?://(?:cdn|unpkg|jsdelivr|fonts\.googleapis|fonts\.gstatic)", html, re.I), "CDN leak detected!"
        assert "</script><img src=x onerror=alert(1)>" not in html, "unescaped XSS payload!"
        assert "<\\/script>" in html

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
        assert model["weekly"]["cooldown"][0]["release_date"] == "2026-10-16"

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
        r_day = run_dash(["build", "--config", str(ws / "profile.json"), "--if-stale", "--now", "2026-10-16"], no_ptr)
        assert r_day.returncode == 0 and r_day.stdout.startswith("BUILT:"), r_day.stdout + r_day.stderr
        m_rel = extract_data(out_html.read_text(encoding="utf-8"))
        assert m_rel["weekly"]["cooldown"] == []  # released on D+15!

        # 4. Refuse to overwrite foreign HTML without generator marker
        foreign = base / "foreign.html"
        foreign.write_text("<html><body>user file</body></html>", encoding="utf-8")
        r_for = run_dash(["build", "--config", str(ws / "profile.json"), "--output", str(foreign), "--now", "2026-10-06"], no_ptr)
        assert r_for.returncode == 2 and "user file" in foreign.read_text(encoding="utf-8")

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

        # 7. Standalone skill copy in path with spaces & Chinese characters
        iso = base / "独立 看板"
        shutil.copytree(SKILL_DIR, iso)
        r_iso = run_dash(["build", "--config", str(ws / "profile.json"), "--output", str(base / "独立 输出" / "dashboard.html"), "--now", "2026-10-06"], no_ptr, script=iso / "scripts/dashboard.py")
        assert r_iso.returncode == 0 and (base / "独立 输出" / "dashboard.html").is_file(), r_iso.stdout + r_iso.stderr

    print("PASS: kaoyan-dashboard (read-only/64-subsets/zero-CDN/KaTeX-inline/XSS/if-stale/cooldown/standalone/overwrite-guard)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
