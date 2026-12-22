#!/usr/bin/env python3
"""Thin repository-root forwarding wrapper for skills/kaoyan-dashboard/scripts/dashboard.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "skills" / "kaoyan-dashboard" / "scripts" / "dashboard.py"


def main() -> int:
    if not TARGET.is_file():
        print(f"ERROR: missing {TARGET}", file=sys.stderr)
        return 2
    proc = subprocess.run([sys.executable, "-B", str(TARGET), *sys.argv[1:]])
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
