#!/usr/bin/env python3
"""Isolated unit tests for kaoyan-politics-essay/scripts/lookup_template.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("lookup_template.py")


def run_cli(
    args: list[str],
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_")}
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        no_ptr = {"KAOYAN_PROFILE_POINTER": str(tmp / "no-ptr.json")}

        # 1. --help under bad KAOYAN_PROFILE exits 0
        r_help = run_cli(["--help"], env_extra={**no_ptr, "KAOYAN_PROFILE": str(tmp / "missing.json")})
        assert r_help.returncode == 0, r_help.stderr

        # 2. UTF-8 BOM handbook with first-line header + multi-digit template code 34-10
        hb = tmp / "bom-handbook.md"
        hb_text = (
            "### [34-1] 实践与认识的辩证关系\n"
            "模板正文一：实践决定认识。\n"
            "\n"
            "### [34-2] 矛盾的普遍性与特殊性\n"
            "模板正文二：具体问题具体分析。\n"
            "\n"
            "### [34-10] 科学技术在社会发展中的作用\n"
            "模板正文十：科技是第一生产力。\n"
            "\n"
            "---\n"
            "不应混入正文的尾部说明。\n"
        )
        hb.write_bytes(b"\xef\xbb\xbf" + hb_text.encode("utf-8"))

        # --list finds 34-1 (despite leading BOM!), 34-2, and multi-digit 34-10 in numeric order
        r_list = run_cli(["--handbook", str(hb), "--list"], env_extra=no_ptr)
        assert r_list.returncode == 0, r_list.stderr
        listed_codes = [line.split("\t", 1)[0] for line in r_list.stdout.strip().splitlines()]
        assert listed_codes == ["34-1", "34-2", "34-10"], listed_codes

        # --codes fetches exact verbatim blocks including 34-1 and 34-10 (without trailing --- note)
        r_codes = run_cli(["--handbook", str(hb), "--codes", "34-1", "[34-10]"], env_extra=no_ptr)
        assert r_codes.returncode == 0, r_codes.stderr
        assert "模板正文一：实践决定认识。" in r_codes.stdout
        assert "模板正文十：科技是第一生产力。" in r_codes.stdout
        assert "不应混入正文的尾部说明" not in r_codes.stdout

        # 3. Missing code exits with status 1
        r_miss = run_cli(["--handbook", str(hb), "--codes", "34-1", "38-99"], env_extra=no_ptr)
        assert r_miss.returncode == 1 and "38-99" in r_miss.stderr, (r_miss.returncode, r_miss.stderr)

        # 4. Non-dict profile.json and truthy non-dict presets rejected cleanly without AttributeError
        for idx, payload in enumerate(([], {"schema": "kaoyan-skills-profile-v1", "presets": ["bad"]})):
            bp = tmp / f"bad-essay-prof-{idx}.json"
            bp.write_text(json.dumps(payload), encoding="utf-8")
            rp = run_cli(["--list"], env_extra={**no_ptr, "KAOYAN_PROFILE": str(bp)})
            assert rp.returncode != 0 and "AttributeError" not in rp.stderr, rp.stderr

    print("PASS: kaoyan-politics-essay lookup_template (--list/--codes/BOM+34-10/missing-code-rc1/profile)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
