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

        # 5. Part/score bounds, year/date/--last validation, --exam filtering, legacy 10-col compat, +99 tz, --help, non-dict profile, concurrency
        rec_script = str(SCRIPTS / "records.py")
        val_env = {"KAOYAN_WRITING_DATA_DIR": str(tmp / "val-db"), "KAOYAN_PROFILE_POINTER": str(tmp / "no-ptr.json")}

        r_bad_part = run([py, "-B", rec_script, "add", "--year", "2024", "--part", "C", "--template", "1", "--words", "100", "--score", "8", "--issues", "拼写", "--focus", "x"], env=val_env)
        assert r_bad_part.returncode != 0

        for bad_args in (
            ["--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", "11", "--issues", "拼写", "--focus", "x"],
            ["--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", "11/15", "--issues", "拼写", "--focus", "x"],
            ["--year", "2024", "--part", "B", "--exam", "en2", "--template", "5", "--words", "160", "--score", "16", "--issues", "拼写", "--focus", "x"],
            ["--year", "2024", "--part", "B", "--exam", "英语二", "--template", "5", "--words", "160", "--score", "16/20", "--issues", "拼写", "--focus", "x"],
            ["--year", "2024", "--part", "B", "--exam", "en1", "--template", "5", "--words", "180", "--score", "21", "--issues", "拼写", "--focus", "x"],
            ["--year", "NOTAYEAR", "--part", "A", "--template", "1", "--words", "100", "--score", "8", "--issues", "拼写", "--focus", "x"],
            ["--year", "1800", "--part", "A", "--template", "1", "--words", "100", "--score", "8", "--issues", "拼写", "--focus", "x"],
            ["--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", "8", "--date", "2026-02-30", "--issues", "拼写", "--focus", "x"],
            ["--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", "8", "--date", "2026-1-5", "--issues", "拼写", "--focus", "x"],
        ):
            rb = run([py, "-B", rec_script, "add", *bad_args], env=val_env)
            assert rb.returncode != 0, f"expected failure for {bad_args}, got rc=0"

        assert run([py, "-B", rec_script, "add", "--year", "2024", "--part", "B", "--exam", "en1", "--template", "5", "--words", "180", "--score", "18", "--issues", "论证断裂", "--focus", "补论据"], env=val_env).returncode == 0
        assert run([py, "-B", rec_script, "add", "--year", "自拟", "--part", "B", "--exam", "英语二", "--template", "none", "--words", "165", "--score", "14/15", "--issues", "数据事实", "--focus", "核对单位"], env=val_env).returncode == 0
        st_en1 = run([py, "-B", rec_script, "stats", "--exam", "en1"], env=val_env)
        st_en2 = run([py, "-B", rec_script, "stats", "--exam", "en2"], env=val_env)
        assert st_en1.returncode == 0 and "篇数: 1" in st_en1.stdout and "平均 18.0" in st_en1.stdout, st_en1.stdout
        assert st_en2.returncode == 0 and "篇数: 1" in st_en2.stdout and "平均 14.0" in st_en2.stdout, st_en2.stdout

        # --last -1 and --last 0 rejected
        for bad_last in ("-1", "0"):
            rl = run([py, "-B", rec_script, "stats", "--last", bad_last], env=val_env)
            assert rl.returncode != 0, f"--last {bad_last} should fail"

        # Legacy 10-column records.csv read seamlessly and upgraded cleanly on add
        leg_dir = tmp / "legacy-10col"
        leg_dir.mkdir()
        (leg_dir / "records.csv").write_text(
            "date,year,part,template,words,score,issues,focus,note,source\n"
            "2026-09-01,2023,A,1,100,8,拼写,检查拼写,,\n",
            encoding="utf-8",
        )
        leg_env = {"KAOYAN_WRITING_DATA_DIR": str(leg_dir), "KAOYAN_PROFILE_POINTER": str(tmp / "no-ptr.json")}
        assert "篇数: 1" in run([py, "-B", rec_script, "stats"], env=leg_env).stdout
        assert run([py, "-B", rec_script, "add", "--year", "2024", "--part", "B", "--exam", "en2", "--template", "none", "--words", "160", "--score", "13", "--issues", "拼写", "--focus", "复查"], env=leg_env).returncode == 0
        assert "篇数: 2" in run([py, "-B", rec_script, "stats"], env=leg_env).stdout

        # timezone: "+99" handled safely without crash
        tz99_dir = tmp / "tz99"
        tz99_prof = tmp / "tz99-prof.json"
        tz99_prof.write_text(json.dumps({"schema": "kaoyan-skills-profile-v1", "timezone": "+99", "paths": {"writing_dir": str(tz99_dir)}}), encoding="utf-8")
        r_tz99 = run([py, "-B", rec_script, "add", "--year", "2024", "--part", "A", "--template", "1", "--words", "100", "--score", "8", "--issues", "拼写", "--focus", "x"], env={"KAOYAN_PROFILE": str(tz99_prof), "KAOYAN_WRITING_DATA_DIR": ""})
        assert r_tz99.returncode == 0, r_tz99.stderr

        # --help under bad KAOYAN_PROFILE exits 0
        r_help = run([py, "-B", rec_script, "--help"], env={"KAOYAN_PROFILE": str(tmp / "missing-prof.json")})
        assert r_help.returncode == 0, r_help.stderr

        # Non-dict profile.json and truthy non-dict paths rejected cleanly without AttributeError
        for idx, payload in enumerate(([], {"schema": "kaoyan-skills-profile-v1", "paths": ["bad"]})):
            bp = tmp / f"bad-w-prof-{idx}.json"
            bp.write_text(json.dumps(payload), encoding="utf-8")
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_") and k != "WRITING_DATA_DIR"}
            clean_env["PYTHONUTF8"] = "1"
            clean_env["KAOYAN_PROFILE"] = str(bp)
            pr = subprocess.run([py, "-B", rec_script, "stats"], env=clean_env, capture_output=True, text=True, encoding="utf-8")
            assert pr.returncode != 0 and "AttributeError" not in pr.stderr, pr.stderr

        # Concurrent 6-process add preserves all 6/6 rows
        conc_dir = tmp / "conc-writing"
        conc_env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_") and k != "WRITING_DATA_DIR"}
        conc_env["PYTHONUTF8"] = "1"
        conc_env["KAOYAN_WRITING_DATA_DIR"] = str(conc_dir)
        conc_env["KAOYAN_PROFILE_POINTER"] = str(tmp / "no-ptr.json")
        procs = [
            subprocess.Popen(
                [py, "-B", rec_script, "add", "--year", str(2019 + i), "--part", "A", "--template", "1", "--words", "100", "--score", "8", "--issues", "拼写", "--focus", f"f{i}"],
                env=conc_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            )
            for i in range(1, 7)
        ]
        for proc in procs:
            out_s, err_s = proc.communicate(timeout=30)
            assert proc.returncode == 0, out_s + err_s
        with (conc_dir / "records.csv").open(encoding="utf-8", newline="") as f:
            assert len(list(csv.DictReader(f))) == 6

    print("PASS: kaoyan-writing essay_check (Part A/B, en1/en2, residue, repeat) and records (add/repeat/reject/BOM-free/stats/timezone/bounds/exam/last/profile/concurrency)")


if __name__ == "__main__":
    main()
