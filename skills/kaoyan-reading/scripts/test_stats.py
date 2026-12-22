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

    print("PASS: kaoyan-reading stats.py (exam-isolation/coexistence/ambig-redo/migration/en2-variant/stats/trend)")


if __name__ == "__main__":
    main()
