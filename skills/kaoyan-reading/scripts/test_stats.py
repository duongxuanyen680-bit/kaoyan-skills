"""Isolated unit tests for kaoyan-reading/scripts/stats.py."""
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
        env = {"KAOYAN_READING_DATA_DIR": str(db)}

        r = run(["init"], env)
        assert r.returncode == 0, r.stderr
        assert not (db / "attempts.csv").read_bytes().startswith(b"\xef\xbb\xbf")
        assert not (db / "errors.csv").read_bytes().startswith(b"\xef\xbb\xbf")

        att = tmp / "attempts.jsonl"
        att.write_text(
            json.dumps({
                "attempt_id": "att-2024-t1",
                "year": "2024",
                "module": "阅读",
                "unit": "Text 1",
                "variant": "",
                "date": "2026-10-01",
                "time_minutes": "18",
                "score_actual": "3",
                "score_low": "",
                "score_high": "",
                "review_page": "reviews/2024-t1.md",
            }, ensure_ascii=False) + "\n"
            + json.dumps({
                "attempt_id": "att-2024-new-en2",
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
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        r = run(["upsert-attempt", "--input", str(att)], env)
        assert r.returncode == 0, r.stderr

        err = tmp / "errors.jsonl"
        err.write_text(
            json.dumps({
                "attempt_id": "att-2024-t1",
                "year": "2024",
                "module": "阅读",
                "unit": "Text 1",
                "variant": "",
                "item": "22",
                "item_type": "例证题",
                "root_cause": "推理",
                "detail_cause": "例子表层冒充论点",
                "result": "做错",
                "issue_details": "只看细节未找前句论点",
                "lesson": "例证题先找它支持哪句观点",
                "date": "2026-10-01",
                "redo_status": "未重做",
                "review_page": "reviews/2024-t1.md",
                "error_group": "",
            }, ensure_ascii=False) + "\n"
            + json.dumps({
                "attempt_id": "att-2024-new-en2",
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
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        r = run(["upsert", "--input", str(err)], env)
        assert r.returncode == 0, r.stderr

        for args in [
            ["validate"],
            ["update-redo", "--year", "2024", "--module", "阅读", "--unit", "Text 1", "--item", "22", "--status", "重做已对"],
            ["stats"],
            ["compare", "--count", "2"],
            ["worst", "--top", "2"],
            ["trend"],
        ]:
            r = run(args, env)
            assert r.returncode == 0, f"{args} failed: {r.stderr}"

        # Verify redo persisted cleanly
        csv_txt = (db / "errors.csv").read_text(encoding="utf-8")
        assert "重做已对" in csv_txt and "多项对应" in csv_txt
    print("PASS: kaoyan-reading stats.py (init/BOM-free/upsert/en2-variant/update-redo/validate/stats/compare/worst/trend)")


if __name__ == "__main__":
    main()
