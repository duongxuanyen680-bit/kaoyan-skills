"""Isolated tests for kaoyan-writing scripts (essay_check.py and records.py)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


def run(cmd, env=None):
    merged = os.environ.copy()
    merged["PYTHONUTF8"] = "1"
    if env:
        merged.update(env)
    return subprocess.run(cmd, env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main():
    py = sys.executable
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # 1. Part A word count excluding salutation/sign-off/date
        part_a = tmp / "part_a.txt"
        words_95 = " ".join(["word"] * 95)
        part_a.write_text(
            f"Dear Professor,\n\n{words_95}.\n\nYours sincerely,\nLi Ming\n12 May 2026\n",
            encoding="utf-8",
        )
        r = run([py, "-B", str(SCRIPTS / "essay_check.py"), str(part_a), "--part", "A"])
        assert r.returncode == 0 and "正文词数: 95" in r.stdout and "OK" in r.stdout, r.stdout

        # 2. Part B en1 vs en2 ranges + bracket residue + repeated structure
        part_b = tmp / "part_b.txt"
        p1 = " ".join(["alpha"] * 45)
        p2 = "Only by working hard can we succeed. Only by reading can we grow. " + " ".join(["beta"] * 50)
        p3 = "This reflects [topic]. " + " ".join(["gamma"] * 45)
        part_b.write_text(f"{p1}.\n\n{p2}.\n\n{p3}.\n", encoding="utf-8")
        r_en1 = run([py, "-B", str(SCRIPTS / "essay_check.py"), str(part_b), "--part", "B", "--exam", "en1"])
        r_en2 = run([py, "-B", str(SCRIPTS / "essay_check.py"), str(part_b), "--part", "B", "--exam", "en2"])
        assert r_en1.returncode == 0 and "超出" in r_en1.stdout and "残留标签: [topic]" in r_en1.stdout and "Only by…can ×2" in r_en1.stdout, r_en1.stdout
        assert r_en2.returncode == 0 and "OK" in r_en2.stdout, r_en2.stdout

        # 3. records.py add, repeat detection, invalid issue rejection, BOM-free CSV, stats
        env = {"KAOYAN_WRITING_DATA_DIR": str(tmp / "db")}
        r1 = run([
            py, "-B", str(SCRIPTS / "records.py"), "add",
            "--year", "2024", "--part", "B", "--template", "5", "--words", "176", "--score", "13",
            "--issues", "数据事实;句式重复", "--focus", "先算倍数再选句", "--source", "essays/2024-B.md",
        ], env=env)
        assert r1.returncode == 0 and "已记录" in r1.stdout, r1.stdout + r1.stderr

        r2 = run([
            py, "-B", str(SCRIPTS / "records.py"), "add",
            "--year", "2025", "--part", "B", "--template", "none", "--words", "168", "--score", "15",
            "--issues", "数据事实", "--focus", "核对单位",
        ], env=env)
        assert r2.returncode == 0 and "重复问题: 数据事实" in r2.stdout, r2.stdout

        r_bad = run([
            py, "-B", str(SCRIPTS / "records.py"), "add",
            "--year", "2025", "--part", "A", "--template", "1", "--words", "100", "--score", "8",
            "--issues", "不存在的类型", "--focus", "x",
        ], env=env)
        assert r_bad.returncode != 0, "Invalid issue should fail"

        csv_bytes = (tmp / "db" / "records.csv").read_bytes()
        assert not csv_bytes.startswith(b"\xef\xbb\xbf"), "records.csv should be BOM-free UTF-8"

        r_st = run([py, "-B", str(SCRIPTS / "records.py"), "stats", "--last", "5"], env=env)
        assert r_st.returncode == 0 and "篇数: 2" in r_st.stdout and "数据事实 2" in r_st.stdout, r_st.stdout

        # 4. Issue #13: workspace timezone governs default date across both midnight boundaries; explicit --date wins
        import csv
        import datetime as dt
        import importlib.util
        import json
        from unittest.mock import patch

        for tz_name, fixed_utc, expected_date in (
            ("Pacific/Kiritimati", dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc), "2026-12-23"),
            ("Etc/GMT+12", dt.datetime(2026, 12, 23, 5, 0, tzinfo=dt.timezone.utc), "2026-12-22"),
        ):
            tz_dir = tmp / f"tz-{tz_name.replace('/', '_')}"
            tz_prof = tmp / f"prof-{tz_name.replace('/', '_')}.json"
            tz_prof.write_text(json.dumps({
                "enabled_subjects": ["writing"],
                "timezone": tz_name,
                "paths": {"writing_dir": str(tz_dir)},
            }), encoding="utf-8")
            with patch.dict(os.environ, {"KAOYAN_PROFILE": str(tz_prof), "KAOYAN_WRITING_DATA_DIR": ""}, clear=False):
                spec = importlib.util.spec_from_file_location("records_tz_test", SCRIPTS / "records.py")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                with patch.object(mod, "_utc_now", return_value=fixed_utc):
                    mod.add(type("A", (), {
                        "year": "2024", "part": "B", "template": "5", "words": "170",
                        "score": "12", "issues": "拼写", "focus": "自检", "date": None, "note": None, "source": None,
                    })())
                    mod.add(type("A", (), {
                        "year": "2024", "part": "A", "template": "1", "words": "100",
                        "score": "8", "issues": "拼写", "focus": "显式", "date": "2026-01-02", "note": None, "source": None,
                    })())
            with (tz_dir / "records.csv").open(encoding="utf-8", newline="") as f:
                tz_rows = list(csv.DictReader(f))
            assert tz_rows[0]["date"] == expected_date, (tz_name, tz_rows)
            assert tz_rows[1]["date"] == "2026-01-02", tz_rows

    print("PASS: kaoyan-writing essay_check (Part A/B, en1/en2, residue, repeat) and records (add/repeat/reject/BOM-free/stats/timezone)")


if __name__ == "__main__":
    main()
