#!/usr/bin/env python3
"""Isolated unit tests for politics-examiner/scripts/summarize_questions.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("summarize_questions.py")


def run_cli(args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_")}
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        input=stdin_text,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def main() -> int:
    # 1. --help exits 0
    r_help = run_cli(["--help"])
    assert r_help.returncode == 0 and "usage:" in r_help.stdout.lower(), r_help.stdout + r_help.stderr

    # 2. Duplicate merge by (source_id, year, number) merges concepts and logs [INFO]
    dup_payload = [
        {
            "source_id": "2025真题",
            "year": 2025,
            "number": 1,
            "source_kind": "真题",
            "concept_status": "可判断",
            "concepts": ["实践与认识"],
            "points": 1,
        },
        {
            "source_id": "2025真题",
            "year": 2025,
            "number": "01",
            "source_kind": "真题",
            "concept_status": "可判断",
            "concepts": ["矛盾普遍性"],
            "points": 1,
        },
    ]
    r_dup = run_cli(["-"], stdin_text=json.dumps(dup_payload, ensure_ascii=False))
    assert r_dup.returncode == 0, r_dup.stderr
    assert "[INFO]" in r_dup.stderr
    res_dup = json.loads(r_dup.stdout)
    assert res_dup["input_rows"] == 2 and res_dup["unique_questions"] == 1 and res_dup["duplicate_rows"] == 1
    assert set(res_dup["questions"][0]["concepts"]) == {"实践与认识", "矛盾普遍性"}

    # 3. Conflict detection (source_kind, concept_status, points) exits 2 with clean ERROR
    for label, second_patch in (
        ("kind", {"source_kind": "练习"}),
        ("status", {"concept_status": "待核"}),
        ("points", {"points": 2}),
    ):
        row1 = dict(dup_payload[0])
        row2 = {**dup_payload[0], **second_patch}
        r_conf = run_cli(["-"], stdin_text=json.dumps([row1, row2], ensure_ascii=False))
        assert r_conf.returncode == 2 and "ERROR:" in r_conf.stderr and "Traceback" not in r_conf.stderr, (
            label,
            r_conf.returncode,
            r_conf.stderr,
        )

    # 4. Mixed sources produce by_source_kind and [WARN]
    with tempfile.TemporaryDirectory() as td:
        mixed_file = Path(td) / "mixed.json"
        mixed_file.write_text(
            json.dumps(
                {
                    "questions": [
                        {
                            "source_id": "2025真题",
                            "year": 2025,
                            "number": 2,
                            "source_kind": "真题",
                            "concept_status": "可判断",
                            "concepts": ["剩余价值"],
                            "points": 1,
                        },
                        {
                            "source_id": "肖1000",
                            "year": None,
                            "number": 10,
                            "source_kind": "练习",
                            "concept_status": "可判断",
                            "concepts": ["剩余价值"],
                            "points": None,
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        r_mix = run_cli([str(mixed_file)])
        assert r_mix.returncode == 0, r_mix.stderr
        assert "[WARN]" in r_mix.stderr
        res_mix = json.loads(r_mix.stdout)
        assert "by_source_kind" in res_mix
        assert set(res_mix["by_source_kind"]) == {"真题", "练习"}
        assert res_mix["by_source_kind"]["真题"]["unique_questions"] == 1
        assert res_mix["by_source_kind"]["练习"]["unique_questions"] == 1

    # 5. Negative, zero, and boolean number rejected cleanly with rc=2
    for bad_num in (-1, "-1", 0, "0", True, False, ""):
        bad_row = [{**dup_payload[0], "number": bad_num}]
        r_bad = run_cli(["-"], stdin_text=json.dumps(bad_row, ensure_ascii=False))
        assert r_bad.returncode == 2 and "ERROR:" in r_bad.stderr and "Traceback" not in r_bad.stderr, (
            bad_num,
            r_bad.returncode,
            r_bad.stderr,
        )

    print("PASS: politics-examiner summarize_questions (--help/duplicate-merge/conflict/mixed-sources/bad-number)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
