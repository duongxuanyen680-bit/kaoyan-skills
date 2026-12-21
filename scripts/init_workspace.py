#!/usr/bin/env python3
"""Initialize a clean pure-local Kaoyan study workspace for kaoyan-skills.

Usage:
  python -X utf8 scripts/init_workspace.py --dir <workspace-path> [--subjects math,vocab,reading,writing,politics,major]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
ALL_SUBJECTS = ["math", "vocab", "reading", "writing", "politics", "major"]


def run_init(script: Path, env: dict[str, str], args: list[str] | None = None) -> None:
    merged = os.environ.copy()
    merged["PYTHONUTF8"] = "1"
    merged.update(env)
    cmd = [sys.executable, "-B", "-X", "utf8", str(script), *(args or ["init"])]
    proc = subprocess.run(cmd, env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"Failed initializing via {script}:\n{proc.stdout}\n{proc.stderr}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Initialize a local study workspace for kaoyan-skills")
    ap.add_argument("--dir", required=True, help="Target workspace directory to initialize")
    ap.add_argument(
        "--subjects",
        default=",".join(ALL_SUBJECTS),
        help="Comma-separated subset of: math,vocab,reading,writing,politics,major",
    )
    args = ap.parse_args()

    subjects = [s.strip() for s in args.subjects.split(",") if s.strip()]
    unknown = [s for s in subjects if s not in ALL_SUBJECTS]
    if unknown:
        ap.error(f"Unknown subject(s): {', '.join(unknown)}")

    ws = Path(args.dir).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    data = ws / "data"
    weekly_out = ws / "weekly-reviews"
    weekly_out.mkdir(parents=True, exist_ok=True)

    paths: dict[str, str] = {"weekly_output_dir": "./weekly-reviews"}

    if "math" in subjects:
        md = data / "math"
        for sub in ("错题", "报告", "来源页"):
            (md / "正文" / sub).mkdir(parents=True, exist_ok=True)
        snap = md / "记录快照.json"
        if not snap.exists():
            snap.write_text(json.dumps({"scope": "local-only", "tables": []}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths["math_dir"] = "./data/math"

    if "vocab" in subjects:
        vd = data / "vocab"
        vd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-vocab/scripts/review.py", {"KAOYAN_VOCAB_DATA_DIR": str(vd)})
        paths["vocab_dir"] = "./data/vocab"

    if "reading" in subjects:
        rd = data / "reading"
        rd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-reading/scripts/stats.py", {"KAOYAN_READING_DATA_DIR": str(rd)})
        paths["reading_dir"] = "./data/reading"

    if "writing" in subjects:
        wd = data / "writing"
        wd.mkdir(parents=True, exist_ok=True)
        rec = wd / "records.csv"
        if not rec.exists():
            rec.write_text("date,year,part,template,words,score,issues,focus,note,source\n", encoding="utf-8")
        paths["writing_dir"] = "./data/writing"

    if "politics" in subjects:
        pd = data / "politics"
        pd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-politics/scripts/politics.py", {"KAOYAN_POLITICS_DATA_DIR": str(pd)})
        paths["politics_dir"] = "./data/politics"

    if "major" in subjects:
        jd = data / "major"
        jd.mkdir(parents=True, exist_ok=True)
        store = jd / "recite-store.json"
        if not store.exists():
            store.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "intervals": [1, 3, 7, 14, 30],
                        "binding": {},
                        "sources": {},
                        "questions": {},
                        "events": [],
                        "plans": {},
                        "batches": {},
                        "synced": {},
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        paths["major_store"] = "./data/major/recite-store.json"

    cfg_path = ws / "workspace.json"
    cfg = {
        "enabled_subjects": [s for s in subjects if s != "writing"],
        "paths": paths,
        "weekly_review": {
            "cooldown_days": 14,
            "quotas": {
                "math_calculus": 5,
                "math_linear_algebra": 5,
                "vocab": 20,
                "reading_passages": 1,
                "politics": 10,
                "major": 1,
            },
        },
    }
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"INITIALIZED: workspace={ws} subjects={subjects} config={cfg_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
