#!/usr/bin/env python3
"""Isolated unit tests for math-examiner/scripts/summarize_csv.py."""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("summarize_csv.py")
FIELDS = [
    "年份", "题号", "题型", "分值", "主章节", "涉及章节", "知识点",
    "考查角度", "核心方法", "难度", "计算量", "陷阱/易错", "同源题", "对应公式手册小节",
]


def run_cli(
    args: list[str],
    env_extra: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_")}
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def write_strict_2021_csv(path: Path) -> None:
    rows: list[dict[str, object]] = []
    # 2021 Math II benchmark: 10 MC (5 pts each = 50), 6 fill (5 pts each = 30), 6 free-response (70 pts total)
    fr_scores = [10, 12, 12, 12, 12, 12]
    for qno in range(1, 23):
        if qno <= 10:
            qtype, pts = "选择题", 5
        elif qno <= 16:
            qtype, pts = "填空题", 5
        else:
            qtype, pts = "解答题", fr_scores[qno - 17]
        chapter = "一 函数、极限与连续" if qno <= 16 else "十 矩阵"
        kp = "极限与连续 > 泰勒展开" if qno <= 16 else "矩阵 > 矩阵秩"
        rows.append({
            "年份": 2021,
            "题号": qno,
            "题型": qtype,
            "分值": pts,
            "主章节": chapter,
            "涉及章节": chapter,
            "知识点": kp,
            "考查角度": "直接计算",
            "核心方法": "标准展开",
            "难度": 3 if qno <= 16 else 4,
            "计算量": "中",
            "陷阱/易错": "无",
            "同源题": "",
            "对应公式手册小节": "1.1",
        })
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        no_ptr = {"KAOYAN_PROFILE_POINTER": str(tmp / "no-ptr.json")}

        # 1. --help under bad KAOYAN_PROFILE succeeds
        r_help = run_cli(["--help"], env_extra={**no_ptr, "KAOYAN_PROFILE": str(tmp / "missing.json")})
        assert r_help.returncode == 0, r_help.stderr

        # 2. Strict mode passes on valid 2021 150-point Math II CSV
        strict_csv = tmp / "strict-2021.csv"
        write_strict_2021_csv(strict_csv)
        r_ok = run_cli([str(strict_csv)], env_extra=no_ptr)
        assert r_ok.returncode == 0, r_ok.stderr
        data = json.loads(r_ok.stdout)
        assert data["questions"] == 22 and data["points"] == 150 and data["hard_questions_subjective"] == 6

        bad_int_csv = tmp / "strict-bad-int.csv"
        bad_int_csv.write_text(
            strict_csv.read_text(encoding="utf-8").replace("2021,1,选择题,5,", "2021,1,选择题,abc,", 1),
            encoding="utf-8",
        )
        r_bi = run_cli([str(bad_int_csv)], env_extra=no_ptr)
        assert r_bi.returncode == 2 and "ERROR:" in r_bi.stderr and "Traceback" not in r_bi.stderr, r_bi.stderr

        # 3. --relaxed mode accepts valid custom CSV and rejects NaN / Infinity / ragged / non-int cleanly
        ok_rel = tmp / "relaxed-ok.csv"
        ok_rel.write_text(
            "年份,题号,分值,主章节,知识点,考查角度\n"
            "2025,1,5,概率论与数理统计,数字特征 > 方差,直接计算\n",
            encoding="utf-8",
        )
        r_rel = run_cli([str(ok_rel), "--relaxed"], env_extra=no_ptr)
        assert r_rel.returncode == 0, r_rel.stderr
        assert json.loads(r_rel.stdout)["points"] == 5.0

        for label, content in (
            ("nan", "年份,题号,分值,主章节,知识点,考查角度\n2025,1,NaN,概率,分布,直接计算\n"),
            ("inf", "年份,题号,分值,主章节,知识点,考查角度\n2025,1,Infinity,概率,分布,直接计算\n"),
            ("neg-inf", "年份,题号,分值,主章节,知识点,考查角度\n2025,1,-inf,概率,分布,直接计算\n"),
            ("bad-year", "年份,题号,分值,主章节,知识点,考查角度\nNOTAYEAR,1,5,概率,分布,直接计算\n"),
            ("ragged-short", "年份,题号,分值,主章节,知识点,考查角度\n2025,1,5\n"),
            ("ragged-long", "年份,题号,分值,主章节,知识点,考查角度\n2025,1,5,概率,分布,直接计算,EXTRA\n"),
        ):
            bad_csv = tmp / f"relaxed-{label}.csv"
            bad_csv.write_text(content, encoding="utf-8")
            rb = run_cli([str(bad_csv), "--relaxed"], env_extra=no_ptr)
            assert rb.returncode == 2 and "ERROR:" in rb.stderr and "Traceback" not in rb.stderr, (
                label,
                rb.returncode,
                rb.stderr,
            )

        # 4. Wrong-exam Math I profile refuses fallback to Math II preset
        m1_dir = tmp / "math1-ws"
        m1_dir.mkdir()
        (m1_dir / "profile.json").write_text(
            json.dumps({"schema": "kaoyan-skills-profile-v1", "exam_profile": {"math": "数学一"}, "presets": {"math_index": None}}, ensure_ascii=False),
            encoding="utf-8",
        )
        r_m1 = run_cli(["--relaxed"], env_extra=no_ptr, cwd=m1_dir)
        assert r_m1.returncode == 2 and "禁止回退到数学二预设" in r_m1.stderr, r_m1.stdout + r_m1.stderr

        # 5. Non-dict profile.json and truthy non-dict presets rejected cleanly without AttributeError
        for idx, payload in enumerate(([], {"schema": "kaoyan-skills-profile-v1", "presets": ["bad"]})):
            bp = tmp / f"bad-prof-{idx}.json"
            bp.write_text(json.dumps(payload), encoding="utf-8")
            rp = run_cli(["--relaxed"], env_extra={**no_ptr, "KAOYAN_PROFILE": str(bp)})
            assert rp.returncode != 0 and "AttributeError" not in rp.stderr, rp.stderr

    print("PASS: math-examiner summarize_csv (strict/relaxed/NaN-Inf/ragged/math1-block/profile)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
