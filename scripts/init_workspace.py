#!/usr/bin/env python3
"""Initialize or safely update a pure-local Kaoyan study workspace (profile.json).

Usage:
  python -B scripts/init_workspace.py --dir ../my-kaoyan-data \
      --subjects math,vocab,reading,writing,politics,major \
      --math-exam 数学一 --english-exam en1 --major-name 408 --set-default
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
ALL_SUBJECTS = ["math", "vocab", "reading", "writing", "politics", "major"]

MATH_EXAM_ALIASES = {"数一": "数学一", "数二": "数学二", "数三": "数学三"}
EN_EXAM_ALIASES = {"英语一": "en1", "英一": "en1", "201": "en1", "英语二": "en2", "英二": "en2", "204": "en2"}


def run_init(script: Path, env: dict[str, str], args: list[str] | None = None) -> None:
    merged = os.environ.copy()
    merged["PYTHONUTF8"] = "1"
    merged.update(env)
    cmd = [sys.executable, "-B", "-X", "utf8", str(script), *(args or ["init"])]
    proc = subprocess.run(cmd, env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"Failed initializing via {script}:\n{proc.stdout}\n{proc.stderr}")


def _deep_merge_defaults(existing: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Preserve user-customized values while filling missing keys from defaults."""
    out = dict(existing)
    for k, v in defaults.items():
        if k not in out:
            out[k] = v
        elif isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge_defaults(out[k], v)
    return out


def _auto_presets(math_exam: str | None, english_exam: str | None, school: str, major_name: str, ws: Path) -> dict[str, str | None]:
    def rel_if_exists(repo_rel: str) -> str | None:
        target = (REPO_ROOT / repo_rel).resolve()
        if not target.exists():
            return None
        try:
            return os.path.relpath(target, ws).replace("\\", "/")
        except ValueError:
            return str(target)

    presets: dict[str, str | None] = {
        "math_index": rel_if_exists("presets/math/math2-2009-2025/question-index-2009-2025.csv") if math_exam == "数学二" else None,
        "english_notes": rel_if_exists("presets/english/english1-2009-2025") if english_exam == "en1" else None,
        "writing_templates": rel_if_exists("presets/english/writing-en1/templates-and-bank.md") if english_exam == "en1" else None,
        "politics_essay": rel_if_exists("presets/politics/essay-2027/recitation-handbook.md"),
        "major_index": rel_if_exists("presets/major/sjtu-827-mse-2015-2025/question-index-2015-2025.csv")
        if ("827" in major_name and ("交大" in school or "SJTU" in school.upper() or "上海交通" in school))
        else None,
    }
    return presets


def _write_active_pointer(profile_path: Path) -> Path:
    env_ptr = os.environ.get("KAOYAN_PROFILE_POINTER")
    ptr = Path(env_ptr).expanduser() if env_ptr else Path.home() / ".config/kaoyan-skills/active-profile.json"
    ptr.parent.mkdir(parents=True, exist_ok=True)
    ptr.write_text(json.dumps({"profile_path": str(profile_path.resolve())}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ptr


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Initialize or update a local study workspace for kaoyan-skills")
    ap.add_argument("--dir", required=True, help="Target workspace directory (recommended: outside the repo, e.g. ../my-kaoyan-data)")
    ap.add_argument(
        "--subjects",
        default=",".join(ALL_SUBJECTS),
        help="Comma-separated subset of: math,vocab,reading,writing,politics,major",
    )
    ap.add_argument("--math-exam", help="数学一 / 数学二 / 数学三（可省略）")
    ap.add_argument("--english-exam", help="en1 / en2 / 英语一 / 英语二（可省略）")
    ap.add_argument("--major-name", default="", help="专业课名称或代码，如 408 / 经济学 / 材料科学基础")
    ap.add_argument("--school", default="", help="目标院校（统考专业课如 408 可留空）")
    ap.add_argument("--target-year", type=int, default=2027)
    ap.add_argument("--timezone", default="Asia/Shanghai")
    ap.add_argument("--set-default", action="store_true", help="将该 profile.json 写入活动配置指针")
    args = ap.parse_args()

    subjects = [s.strip() for s in args.subjects.split(",") if s.strip()]
    unknown = [s for s in subjects if s not in ALL_SUBJECTS]
    if unknown:
        ap.error(f"Unknown subject(s): {', '.join(unknown)}")

    math_exam = MATH_EXAM_ALIASES.get(args.math_exam.strip(), args.math_exam.strip()) if args.math_exam else None
    english_exam = EN_EXAM_ALIASES.get(args.english_exam.strip(), args.english_exam.strip()) if args.english_exam else None
    if english_exam and english_exam not in {"en1", "en2"}:
        ap.error("--english-exam must be en1/en2/英语一/英语二")

    ws = Path(args.dir).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    data = ws / "data"
    weekly_out = ws / "weekly-reviews"
    weekly_out.mkdir(parents=True, exist_ok=True)

    paths: dict[str, str] = {"weekly_output_dir": "./weekly-reviews"}

    if "math" in subjects:
        md = data / "math"
        for sub in ("错题", "题干", "报告", "来源页"):
            (md / "正文" / sub).mkdir(parents=True, exist_ok=True)
        snap = md / "记录快照.json"
        if not snap.exists():
            snap.write_text(json.dumps({"scope": "local-only", "tables": []}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths["math_dir"] = "./data/math"

    if "vocab" in subjects:
        vd = data / "vocab"
        vd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-vocab/scripts/review.py", {"KAOYAN_VOCAB_DATA_DIR": str(vd), "KAOYAN_PROFILE_POINTER": str(ws / ".no-ptr")})
        paths["vocab_dir"] = "./data/vocab"

    if "reading" in subjects:
        rd = data / "reading"
        rd.mkdir(parents=True, exist_ok=True)
        run_init(SKILLS_DIR / "kaoyan-reading/scripts/stats.py", {"KAOYAN_READING_DATA_DIR": str(rd), "KAOYAN_PROFILE_POINTER": str(ws / ".no-ptr")})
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
        run_init(SKILLS_DIR / "kaoyan-politics/scripts/politics.py", {"KAOYAN_POLITICS_DATA_DIR": str(pd), "KAOYAN_PROFILE_POINTER": str(ws / ".no-ptr")})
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

    if "math" not in subjects:
        math_modules: dict[str, int] = {}
    elif math_exam in {"数学一", "数学三"}:
        math_modules = {"高等数学": 4, "线性代数": 3, "概率论与数理统计": 3}
    else:
        math_modules = {"高等数学": 5, "线性代数": 5}

    cfg_path = ws / "profile.json"
    existing: dict[str, Any] = {}
    if cfg_path.is_file():
        existing = json.loads(cfg_path.read_text(encoding="utf-8-sig"))

    base_profile: dict[str, Any] = {
        "schema": "kaoyan-skills-profile-v1",
        "exam_profile": {
            "math": math_exam if "math" in subjects else None,
            "english": english_exam,
            "major_name": args.major_name,
            "school": args.school,
            "target_year": args.target_year,
        },
        "timezone": args.timezone,
        "enabled_subjects": subjects,
        "paths": paths,
        "presets": _auto_presets(math_exam if "math" in subjects else None, english_exam, args.school, args.major_name, ws),
        "defaults": {
            "vocab_batch_size": 20,
            "major_daily_minutes": 30,
            "major_intervals": [1, 3, 7, 14, 30],
            "explanation_depth": "standard",
        },
        "weekly_review": {
            "enabled_modules": [s for s in subjects if s != "writing"],
            "cooldown_days": 14,
            "quotas": {
                "math_modules": math_modules,
                "vocab": 20,
                "reading_passages": 1,
                "politics": 10,
                "major": 1,
            },
        },
    }

    if existing:
        # Preserve existing customized quotas, paths, defaults, presets, and exam_profile fields;
        # only fill missing keys or apply explicitly passed CLI exam metadata.
        merged = _deep_merge_defaults(existing, base_profile)
        for sub_name in subjects:
            if sub_name not in merged.get("enabled_subjects", []):
                merged.setdefault("enabled_subjects", []).append(sub_name)
        if args.math_exam is not None:
            merged["exam_profile"]["math"] = math_exam
        if args.english_exam is not None:
            merged["exam_profile"]["english"] = english_exam
        if args.major_name:
            merged["exam_profile"]["major_name"] = args.major_name
        if args.school:
            merged["exam_profile"]["school"] = args.school
        cfg = merged
    else:
        cfg = base_profile

    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ptr_msg = ""
    if args.set_default:
        ptr = _write_active_pointer(cfg_path)
        ptr_msg = f" pointer={ptr}"

    print(f"INITIALIZED: workspace={ws} subjects={subjects} profile={cfg_path}{ptr_msg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
