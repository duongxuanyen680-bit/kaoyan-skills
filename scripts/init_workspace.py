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


def _is_repo_auto_preset(value: str | None, ws: Path, repo_rel: str) -> bool:
    if not value:
        return False
    raw = Path(str(value)).expanduser()
    resolved = raw.resolve() if raw.is_absolute() else (ws / raw).resolve()
    return resolved == (REPO_ROOT / repo_rel).resolve()


def _refresh_preset_field(
    merged: dict[str, Any],
    ws: Path,
    key: str,
    new_val: str | None,
    known_auto_rels: list[str],
    reason: str,
) -> None:
    presets = merged.setdefault("presets", {})
    old = presets.get(key)
    if not old or any(_is_repo_auto_preset(old, ws, rel) for rel in known_auto_rels):
        presets[key] = new_val
    elif old != new_val:
        print(f"[WARN] 保留自定义 presets.{key}={old}；{reason}后请核对是否匹配新卷种。")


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
        default=None,
        help="Comma-separated subset of: math,vocab,reading,writing,politics,major (new workspace defaults to all; updating preserves existing when omitted)",
    )
    ap.add_argument("--math-exam", help="数学一 / 数学二 / 数学三（可省略）")
    ap.add_argument("--english-exam", help="en1 / en2 / 英语一 / 英语二（可省略）")
    ap.add_argument("--major-name", default="", help="专业课名称或代码，如 408 / 经济学 / 材料科学基础")
    ap.add_argument("--school", default="", help="目标院校（统考专业课如 408 可留空）")
    ap.add_argument("--target-year", type=int, default=None, help="目标考研年份（新建默认 2027；更新时仅在显式传入时修改）")
    ap.add_argument("--exam-date", default=None, help="可选考试日期 YYYY-MM-DD（用于看板倒计时显示）")
    ap.add_argument("--timezone", default=None, help="时区（新建默认 Asia/Shanghai；更新时仅在显式传入时修改）")
    ap.add_argument("--with-dashboard", action="store_true", help="补齐默认 dashboard 与可选 integrations 配置段并提示构建命令")
    ap.add_argument("--set-default", action="store_true", help="将该 profile.json 写入活动配置指针")
    args = ap.parse_args()

    ws = Path(args.dir).expanduser().resolve()
    ws.mkdir(parents=True, exist_ok=True)
    cfg_path = ws / "profile.json"
    existing: dict[str, Any] = {}
    if cfg_path.is_file():
        existing = json.loads(cfg_path.read_text(encoding="utf-8-sig"))

    if args.subjects is None:
        if existing:
            prev_subjects = [s for s in (existing.get("enabled_subjects") or []) if s in ALL_SUBJECTS]
            subjects = list(prev_subjects)
        else:
            subjects = list(ALL_SUBJECTS)
    else:
        req_subjects = [s.strip() for s in args.subjects.split(",") if s.strip()]
        unknown = [s for s in req_subjects if s not in ALL_SUBJECTS]
        if unknown:
            ap.error(f"Unknown subject(s): {', '.join(unknown)}")
        if existing:
            prev_subjects = [s for s in (existing.get("enabled_subjects") or []) if s in ALL_SUBJECTS]
            subjects = list(dict.fromkeys(prev_subjects + [s for s in req_subjects if s not in prev_subjects]))
        else:
            subjects = req_subjects

    math_exam = MATH_EXAM_ALIASES.get(args.math_exam.strip(), args.math_exam.strip()) if args.math_exam else None
    english_exam = EN_EXAM_ALIASES.get(args.english_exam.strip(), args.english_exam.strip()) if args.english_exam else None
    if english_exam and english_exam not in {"en1", "en2"}:
        ap.error("--english-exam must be en1/en2/英语一/英语二")
    if args.exam_date is not None:
        from datetime import date as _dt_date
        try:
            _dt_date.fromisoformat(args.exam_date.strip()[:10])
        except ValueError:
            ap.error("--exam-date must be YYYY-MM-DD")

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

    default_math_q2 = {"高等数学": 5, "线性代数": 5}
    default_math_q13 = {"高等数学": 4, "线性代数": 3, "概率论与数理统计": 3}
    default_target_year = 2027
    default_timezone = "Asia/Shanghai"
    effective_target_year = args.target_year if args.target_year is not None else default_target_year
    effective_timezone = args.timezone if args.timezone is not None else default_timezone

    if "math" not in subjects:
        math_modules: dict[str, int] = {}
    elif math_exam in {"数学一", "数学三"}:
        math_modules = dict(default_math_q13)
    else:
        math_modules = dict(default_math_q2)

    base_profile: dict[str, Any] = {
        "schema": "kaoyan-skills-profile-v1",
        "exam_profile": {
            "math": math_exam if "math" in subjects else None,
            "english": english_exam,
            "major_name": args.major_name,
            "school": args.school,
            "target_year": effective_target_year,
        },
        "timezone": effective_timezone,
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

    dashboard_defaults: dict[str, Any] = {
        "mode": "static",
        "output": "./views/dashboard.html",
        "refresh": "manual",
        "resources": [],
        "views": [],
    }
    integrations_defaults: dict[str, Any] = {
        "notion": {"enabled": False, "mode": "mirror", "subjects": [], "target_ref": ""},
        "obsidian": {"enabled": False, "mode": "export", "subjects": [], "target_ref": ""},
        "anki": {"enabled": False, "mode": "export", "subjects": [], "target_ref": ""},
    }

    if args.exam_date is not None:
        base_profile["exam_profile"]["exam_date"] = args.exam_date.strip()[:10]
    if args.with_dashboard:
        base_profile["dashboard"] = dashboard_defaults
        base_profile["integrations"] = integrations_defaults

    if existing:
        # Preserve existing customized quotas, paths, defaults, presets, and exam_profile fields;
        # sync newly added subjects into default weekly_review.enabled_modules and refresh auto-bound presets on exam switch.
        prev_subjects = list(existing.get("enabled_subjects") or [])
        newly_added = [s for s in subjects if s not in prev_subjects]
        old_math_modules = ((existing.get("weekly_review") or {}).get("quotas") or {}).get("math_modules")
        old_math_snapshot = dict(old_math_modules) if isinstance(old_math_modules, dict) else None
        merged = _deep_merge_defaults(existing, base_profile)
        merged["enabled_subjects"] = list(dict.fromkeys(prev_subjects + newly_added))

        wr = merged.setdefault("weekly_review", {})
        if not isinstance(wr.get("enabled_modules"), list):
            wr["enabled_modules"] = [s for s in prev_subjects if s != "writing"]
        for s in newly_added:
            if s != "writing" and s not in wr["enabled_modules"]:
                wr["enabled_modules"].append(s)
        manually_disabled = [s for s in subjects if s in prev_subjects and s != "writing" and s not in wr["enabled_modules"]]
        if manually_disabled:
            print(f"[NOTE] 保留 weekly_review.enabled_modules 中手动停用的科目：{','.join(manually_disabled)}")

        ep = merged.setdefault("exam_profile", {})
        if args.math_exam is not None:
            ep["math"] = math_exam
        if args.english_exam is not None:
            ep["english"] = english_exam
        if args.major_name:
            ep["major_name"] = args.major_name
        if args.school:
            ep["school"] = args.school
        if args.target_year is not None:
            ep["target_year"] = args.target_year
        if args.exam_date is not None:
            ep["exam_date"] = args.exam_date.strip()[:10]
        if args.timezone is not None:
            merged["timezone"] = args.timezone
        if args.with_dashboard:
            merged["dashboard"] = _deep_merge_defaults(merged.get("dashboard") or {}, dashboard_defaults)
            merged["integrations"] = _deep_merge_defaults(merged.get("integrations") or {}, integrations_defaults)

        new_auto = _auto_presets(ep.get("math"), ep.get("english"), str(ep.get("school") or ""), str(ep.get("major_name") or ""), ws)
        quotas = wr.setdefault("quotas", {})
        if args.math_exam is not None:
            _refresh_preset_field(
                merged, ws, "math_index", new_auto["math_index"],
                ["presets/math/math2-2009-2025/question-index-2009-2025.csv"],
                "切换数学卷种",
            )
            target_default = default_math_q13 if math_exam in {"数学一", "数学三"} else default_math_q2
            if old_math_snapshot in (None, {}, default_math_q2, default_math_q13):
                quotas["math_modules"] = dict(target_default)
            else:
                quotas["math_modules"] = dict(old_math_snapshot)
                print(f"[NOTE] 保留自定义 math_modules={old_math_snapshot}（合计 {sum(old_math_snapshot.values())} 题）")
        elif "math" in newly_added and not old_math_snapshot:
            quotas["math_modules"] = dict(math_modules)
        elif old_math_snapshot is not None:
            quotas["math_modules"] = dict(old_math_snapshot)
        if args.english_exam is not None:
            _refresh_preset_field(
                merged, ws, "english_notes", new_auto["english_notes"],
                ["presets/english/english1-2009-2025"],
                "切换英语卷种",
            )
            _refresh_preset_field(
                merged, ws, "writing_templates", new_auto["writing_templates"],
                ["presets/english/writing-en1/templates-and-bank.md"],
                "切换英语卷种",
            )
        if args.major_name or args.school:
            _refresh_preset_field(
                merged, ws, "major_index", new_auto["major_index"],
                ["presets/major/sjtu-827-mse-2015-2025/question-index-2015-2025.csv"],
                "切换专业课或院校",
            )
        cfg = merged
    else:
        cfg = base_profile

    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ptr_msg = ""
    if args.set_default:
        ptr = _write_active_pointer(cfg_path)
        ptr_msg = f" pointer={ptr}"

    ep_final = cfg.get("exam_profile") or {}
    mm_final = ((cfg.get("weekly_review") or {}).get("quotas") or {}).get("math_modules") or {}
    math_total = sum(int(v) for v in mm_final.values()) if isinstance(mm_final, dict) else 0
    print(
        f"INITIALIZED: workspace={ws} subjects={cfg.get('enabled_subjects')} "
        f"math={ep_final.get('math')} english={ep_final.get('english')} "
        f"target_year={ep_final.get('target_year')} timezone={cfg.get('timezone')} "
        f"math_quota_total={math_total} profile={cfg_path}{ptr_msg}"
    )
    if args.with_dashboard:
        print(f"NEXT: python -B scripts/dashboard.py build --config \"{cfg_path}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
