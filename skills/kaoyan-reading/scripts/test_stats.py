"""Isolated unit tests for kaoyan-reading/scripts/stats.py."""
import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

STATS = Path(__file__).resolve().parent / "stats.py"


def run(args, env):
    merged = os.environ.copy()
    merged["PYTHONUTF8"] = "1"
    merged.update(env)
    return subprocess.run([sys.executable, "-B", str(STATS), *args], env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        db = tmp / "db"
        env = {"KAOYAN_READING_DATA_DIR": str(db), "KAOYAN_PROFILE_POINTER": str(tmp / "no-pointer.json")}

        r = run(["init"], env)
        assert r.returncode == 0, r.stderr
        assert not (db / "attempts.csv").read_bytes().startswith(b"\xef\xbb\xbf")
        assert not (db / "errors.csv").read_bytes().startswith(b"\xef\xbb\xbf")

        # Coexistence test: 2024 en1 Text 1 Q21 AND 2024 en2 Text 1 Q21 must not overwrite each other
        att = tmp / "attempts.jsonl"
        att.write_text(
            "\n".join([
                json.dumps({
                    "attempt_id": "att-en1-2024-t1",
                    "exam": "en1",
                    "year": "2024",
                    "module": "阅读",
                    "unit": "Text 1",
                    "variant": "",
                    "date": "2026-10-01",
                    "time_minutes": "18",
                    "score_actual": "3",
                    "score_low": "",
                    "score_high": "",
                    "review_page": "reviews/en1-2024-t1.md",
                }, ensure_ascii=False),
                json.dumps({
                    "attempt_id": "att-en2-2024-t1",
                    "exam": "en2",
                    "year": "2024",
                    "module": "阅读",
                    "unit": "Text 1",
                    "variant": "",
                    "date": "2026-10-01",
                    "time_minutes": "15",
                    "score_actual": "4",
                    "score_low": "",
                    "score_high": "",
                    "review_page": "reviews/en2-2024-t1.md",
                }, ensure_ascii=False),
                json.dumps({
                    "attempt_id": "att-2024-new-en2",
                    "exam": "en2",
                    "year": "2024",
                    "module": "新题型",
                    "unit": "新题型",
                    "variant": "多项对应",
                    "date": "2026-10-02",
                    "time_minutes": "12",
                    "score_actual": "4",
                    "score_low": "",
                    "score_high": "",
                    "review_page": "",
                }, ensure_ascii=False),
            ]) + "\n",
            encoding="utf-8",
        )
        r = run(["upsert-attempt", "--input", str(att)], env)
        assert r.returncode == 0, r.stderr

        err = tmp / "errors.jsonl"
        err.write_text(
            "\n".join([
                json.dumps({
                    "attempt_id": "att-en1-2024-t1",
                    "exam": "en1",
                    "year": "2024",
                    "module": "阅读",
                    "unit": "Text 1",
                    "variant": "",
                    "item": "21",
                    "item_type": "例证题",
                    "root_cause": "推理",
                    "detail_cause": "例子表层冒充论点",
                    "result": "做错",
                    "issue_details": "只看细节未找前句论点",
                    "lesson": "英一例证题先找它支持哪句观点",
                    "date": "2026-10-01",
                    "redo_status": "未重做",
                    "review_page": "reviews/en1-2024-t1.md",
                    "error_group": "",
                }, ensure_ascii=False),
                json.dumps({
                    "attempt_id": "att-en2-2024-t1",
                    "exam": "en2",
                    "year": "2024",
                    "module": "阅读",
                    "unit": "Text 1",
                    "variant": "",
                    "item": "21",
                    "item_type": "细节题",
                    "root_cause": "定位",
                    "detail_cause": "限定词漏看",
                    "result": "做错",
                    "issue_details": "漏看 only 限定",
                    "lesson": "英二细节题先圈限定词",
                    "date": "2026-10-01",
                    "redo_status": "未重做",
                    "review_page": "reviews/en2-2024-t1.md",
                    "error_group": "",
                }, ensure_ascii=False),
                json.dumps({
                    "attempt_id": "att-2024-new-en2",
                    "exam": "en2",
                    "year": "2024",
                    "module": "新题型",
                    "unit": "新题型",
                    "variant": "多项对应",
                    "item": "41",
                    "item_type": "匹配题",
                    "root_cause": "定位",
                    "detail_cause": "主体混淆",
                    "result": "做错",
                    "issue_details": "把 B 的观点配给 A",
                    "lesson": "匹配前先核人名边界",
                    "date": "2026-10-02",
                    "redo_status": "未重做",
                    "review_page": "",
                    "error_group": "",
                }, ensure_ascii=False),
            ]) + "\n",
            encoding="utf-8",
        )
        r = run(["upsert", "--input", str(err)], env)
        assert r.returncode == 0, r.stderr

        # Both en1 and en2 Q21 must persist
        with (db / "errors.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 3, f"expected 3 rows, got {len(rows)}: {rows}"
        assert {(row["exam"], row["item"]) for row in rows} == {("en1", "21"), ("en2", "21"), ("en2", "41")}

        # Ambiguous update-redo without --exam must fail
        ambig = run(["update-redo", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "21", "--status", "重做已对"], env)
        assert ambig.returncode != 0 and "--exam" in ambig.stderr

        # Explicit --exam updates only the targeted exam row
        r = run(["update-redo", "--exam", "en1", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "21", "--status", "重做已对"], env)
        assert r.returncode == 0, r.stderr
        with (db / "errors.csv").open(encoding="utf-8", newline="") as f:
            by_exam = {row["exam"]: row["redo_status"] for row in csv.DictReader(f) if row["item"] == "21"}
        assert by_exam == {"en1": "重做已对", "en2": "未重做"}, by_exam

        for args in [
            ["validate"],
            ["stats"],
            ["stats", "--exam", "en2"],
            ["compare", "--count", "3"],
            ["worst", "--top", "3"],
            ["trend"],
        ]:
            r = run(args, env)
            assert r.returncode == 0, f"{args} failed: {r.stderr}"

        # Migration test: previous schema (no exam column) migrates safely with backup and exam=待确认
        mig_db = tmp / "mig-db"
        mig_db.mkdir()
        (mig_db / "attempts.csv").write_text(
            "attempt_id,year,module,unit,variant,date,time_minutes,score_actual,score_low,score_high,review_page\n"
            "old-1,2023,阅读,Text 2,,2026-09-01,15,3,,,\n",
            encoding="utf-8",
        )
        (mig_db / "errors.csv").write_text(
            "attempt_id,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group\n"
            "old-1,2023,阅读,Text 2,,26,细节题,定位,定位偏移,做错,,回原文定位,2026-09-01,未重做,,\n",
            encoding="utf-8",
        )
        mig_env = {"KAOYAN_READING_DATA_DIR": str(mig_db), "KAOYAN_PROFILE_POINTER": str(tmp / "no-pointer.json")}
        r = run(["migrate"], mig_env)
        assert r.returncode == 0, r.stderr
        assert list(mig_db.glob("*.pre-migration-*.bak")), "expected backup files"
        with (mig_db / "errors.csv").open(encoding="utf-8", newline="") as f:
            mig_rows = list(csv.DictReader(f))
        assert len(mig_rows) == 1 and mig_rows[0]["exam"] == "待确认"
        assert run(["validate"], mig_env).returncode == 0
        # Idempotent re-migrate
        assert run(["migrate"], mig_env).returncode == 0

        # Issue #3.2 regression: replay original error JSONL preserves redo_status (both 重做已对 and 重做仍错)
        rep_db = tmp / "replay-db"
        rep_env = {"KAOYAN_READING_DATA_DIR": str(rep_db), "KAOYAN_PROFILE_POINTER": str(tmp / "no-pointer.json")}
        rep_att = tmp / "rep-att.jsonl"
        rep_att.write_text(
            json.dumps({"attempt_id": "att-r1", "exam": "en2", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-01"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        assert run(["upsert-attempt", "--input", str(rep_att)], rep_env).returncode == 0
        rep_err_omitted = tmp / "rep-err-omitted.jsonl"
        rep_err_omitted.write_text(
            json.dumps({
                "attempt_id": "att-r1", "exam": "en2", "year": "2024", "module": "阅读", "unit": "Text 1", "variant": "",
                "item": "21", "item_type": "细节题", "root_cause": "定位", "detail_cause": "定位偏", "result": "做错",
                "lesson": "回原文", "date": "2026-10-01",
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        rep_err_explicit_init = tmp / "rep-err-init.jsonl"
        rep_err_explicit_init.write_text(
            json.dumps({
                "attempt_id": "att-r1", "exam": "en2", "year": "2024", "module": "阅读", "unit": "Text 1", "variant": "",
                "item": "21", "item_type": "细节题", "root_cause": "定位", "detail_cause": "定位偏", "result": "做错",
                "lesson": "回原文", "date": "2026-10-01", "redo_status": "未重做",
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        assert run(["upsert", "--input", str(rep_err_omitted)], rep_env).returncode == 0
        for expected_status in ("重做已对", "重做仍错"):
            assert run(["update-redo", "--exam", "en2", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "21", "--status", expected_status], rep_env).returncode == 0
            for replay_file in (rep_err_omitted, rep_err_explicit_init):
                assert run(["upsert", "--input", str(replay_file)], rep_env).returncode == 0
                with (rep_db / "errors.csv").open(encoding="utf-8", newline="") as f:
                    got = list(csv.DictReader(f))[0]["redo_status"]
                assert got == expected_status, f"replay reverted {expected_status} -> {got}"

        # Issue #4 P1-3 regression: block unilateral attempt mutation and catch cross-metadata corruption in validate
        for mutate_patch in (
            {"exam": "en1"},
            {"year": "2023"},
            {"unit": "Text 2"},
        ):
            bad_att = tmp / "bad-att.jsonl"
            obj = {"attempt_id": "att-r1", "exam": "en2", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-01", **mutate_patch}
            bad_att.write_text(json.dumps(obj, ensure_ascii=False) + "\n", encoding="utf-8")
            mut = run(["upsert-attempt", "--input", str(bad_att)], rep_env)
            assert mut.returncode != 0 and "禁止单边修改" in mut.stderr, mut.stdout + mut.stderr
        # Non-identity field update (time_minutes) still allowed
        ok_att = tmp / "ok-att.jsonl"
        ok_att.write_text(json.dumps({"attempt_id": "att-r1", "exam": "en2", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-01", "time_minutes": "18"}, ensure_ascii=False) + "\n", encoding="utf-8")
        assert run(["upsert-attempt", "--input", str(ok_att)], rep_env).returncode == 0
        # Corrupt attempts.csv directly -> validate must fail
        att_raw = (rep_db / "attempts.csv").read_text(encoding="utf-8")
        (rep_db / "attempts.csv").write_text(att_raw.replace("en2", "en1", 1), encoding="utf-8")
        val_bad = run(["validate"], rep_env)
        assert val_bad.returncode != 0 and "关联字段不一致" in val_bad.stderr, val_bad.stdout + val_bad.stderr

        # Issue #6 (reading): replay same attempt keeps 重做已对; newer attempt resets to 未重做; backdated/same-day rejected
        r6_db = tmp / "r6-db"
        r6_env = {"KAOYAN_READING_DATA_DIR": str(r6_db), "KAOYAN_PROFILE_POINTER": str(tmp / "no-pointer.json")}
        r6_atts = tmp / "r6-atts.jsonl"
        r6_atts.write_text(
            "\n".join([
                json.dumps({"attempt_id": "A", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-01"}),
                json.dumps({"attempt_id": "B", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-15"}),
                json.dumps({"attempt_id": "C-same", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "date": "2026-10-15"}),
            ]) + "\n",
            encoding="utf-8",
        )
        assert run(["upsert-attempt", "--input", str(r6_atts)], r6_env).returncode == 0
        err_a = tmp / "r6-ea.jsonl"
        err_a.write_text(json.dumps({
            "attempt_id": "A", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "variant": "",
            "item": "21", "item_type": "细节题", "root_cause": "定位", "detail_cause": "限定词", "result": "做错",
            "lesson": "先圈限定词", "date": "2026-10-01", "redo_status": "未重做", "review_page": "A.md",
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        err_b = tmp / "r6-eb.jsonl"
        err_b.write_text(json.dumps({
            "attempt_id": "B", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "variant": "",
            "item": "21", "item_type": "细节题", "root_cause": "定位", "detail_cause": "主语", "result": "做错",
            "lesson": "核对主语", "date": "2026-10-15", "redo_status": "未重做", "review_page": "B.md",
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        err_c = tmp / "r6-ec.jsonl"
        err_c.write_text(json.dumps({
            "attempt_id": "C-same", "exam": "en1", "year": "2024", "module": "阅读", "unit": "Text 1", "variant": "",
            "item": "21", "item_type": "细节题", "root_cause": "推理", "detail_cause": "同日歧义", "result": "做错",
            "lesson": "同日冲突", "date": "2026-10-15", "redo_status": "未重做", "review_page": "C.md",
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        assert run(["upsert", "--input", str(err_a)], r6_env).returncode == 0
        assert run(["update-redo", "--exam", "en1", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "21", "--status", "重做已对"], r6_env).returncode == 0
        assert run(["upsert", "--input", str(err_a)], r6_env).returncode == 0
        with (r6_db / "errors.csv").open(encoding="utf-8", newline="") as f:
            assert list(csv.DictReader(f))[0]["redo_status"] == "重做已对"
        # Newer attempt B resets redo_status to 未重做!
        assert run(["upsert", "--input", str(err_b)], r6_env).returncode == 0
        with (r6_db / "errors.csv").open(encoding="utf-8", newline="") as f:
            row_b = list(csv.DictReader(f))[0]
            assert row_b["attempt_id"] == "B" and row_b["redo_status"] == "未重做", row_b
        assert run(["update-redo", "--exam", "en1", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "21", "--status", "重做仍错"], r6_env).returncode == 0
        # Backfilling older A over B must be rejected
        back_res = run(["upsert", "--input", str(err_a)], r6_env)
        assert back_res.returncode != 0 and "较早作答" in back_res.stderr, back_res.stdout + back_res.stderr
        # Same-day different attempt_id must be rejected
        same_res = run(["upsert", "--input", str(err_c)], r6_env)
        assert same_res.returncode != 0 and "时序不明" in same_res.stderr, same_res.stdout + same_res.stderr
        with (r6_db / "errors.csv").open(encoding="utf-8", newline="") as f:
            row_after = list(csv.DictReader(f))[0]
            assert row_after["attempt_id"] == "B" and row_after["redo_status"] == "重做仍错", row_after

    print("PASS: kaoyan-reading stats.py (exam-isolation/coexistence/ambig-redo/replay-preserve/chronology/link-integrity/migration/en2-variant/stats/trend)")


if __name__ == "__main__":
    main()
