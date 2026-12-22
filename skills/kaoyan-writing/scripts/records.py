"""Local practice log for kaoyan-writing. Pure-local CSV, BOM-free UTF-8.

python -X utf8 records.py add --year 2024 --part B --template 5 --words 176 --score 13 \
    --issues "数据事实;句式重复" --focus "先算倍数再选句" [--date 2026-09-30] [--note "..."]
python -X utf8 records.py stats [--part A|B] [--last N]
"""
import argparse
import csv
import datetime
import json
import os
from collections import Counter
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]


def _load_active_profile():
    candidates = []
    if os.environ.get("KAOYAN_PROFILE"):
        candidates.append(Path(os.environ["KAOYAN_PROFILE"]).expanduser())
    candidates.append(Path.cwd() / "profile.json")
    pointer_env = os.environ.get("KAOYAN_PROFILE_POINTER")
    pointer = Path(pointer_env).expanduser() if pointer_env else Path.home() / ".config/kaoyan-skills/active-profile.json"
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("profile_path"):
                candidates.append(Path(data["profile_path"]).expanduser())
        except (OSError, json.JSONDecodeError):
            pass
    for p in candidates:
        if not p.is_file():
            continue
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                return cfg, p.resolve()
        except (OSError, json.JSONDecodeError):
            continue
    return None


def _resolve_data_dir() -> Path:
    env_dir = os.environ.get("KAOYAN_WRITING_DATA_DIR") or os.environ.get("WRITING_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("writing_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
    return SKILL_ROOT / "data"


DATA_DIR = _resolve_data_dir()
DATA = DATA_DIR / "records.csv"
FIELDS = ["date", "year", "part", "template", "words", "score", "issues", "focus", "note", "source"]
ISSUES = {
    "任务缺项", "结构错位", "数据事实", "格式署名", "倒装虚拟", "槽位词性", "分词主语",
    "主谓时态", "冠词单复数", "拼写", "标签残留", "泛化填空", "论证断裂", "句式重复",
    "字数分段", "表达单调",
}


def load():
    if not DATA.exists():
        return []
    with DATA.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def add(a):
    issues = [i.strip() for i in a.issues.split(";") if i.strip()]
    bad = [i for i in issues if i not in ISSUES]
    if bad:
        raise SystemExit(f"未知问题类型: {bad}；可选: {sorted(ISSUES)}")
    rows = load()
    past = Counter(i for r in rows for i in r["issues"].split(";") if i)
    DATA.parent.mkdir(parents=True, exist_ok=True)
    new = not DATA.exists()
    with DATA.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow({
            "date": a.date or datetime.date.today().isoformat(),
            "year": a.year,
            "part": a.part,
            "template": a.template,
            "words": a.words,
            "score": a.score,
            "issues": ";".join(issues),
            "focus": a.focus,
            "note": a.note or "",
            "source": a.source or "",
        })
    print("已记录。")
    for i in issues:
        if past[i]:
            print(f"  重复问题: {i}（此前 {past[i]} 次，本次第 {past[i] + 1} 次）")


def stats(a):
    rows = [r for r in load() if not a.part or r["part"] == a.part]
    rows = rows[-a.last:] if a.last else rows
    if not rows:
        print("暂无记录。")
        return
    print(f"篇数: {len(rows)}")
    for part in "AB":
        s = [float(r["score"]) for r in rows if r["part"] == part and r["score"]]
        if s:
            print(f"Part {part} 估分: 平均 {sum(s) / len(s):.1f}，最近 {' → '.join(f'{x:g}' for x in s[-5:])}")
    c = Counter(i for r in rows for i in r["issues"].split(";") if i)
    print("问题频次:", "，".join(f"{k} {v}" for k, v in c.most_common()))
    print("最近重点:", rows[-1]["focus"])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    for k in ["year", "part", "template", "words", "score", "issues", "focus"]:
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--date")
    p.add_argument("--note")
    p.add_argument("--source", help="习作来源路径或标识（可选）")
    s = sub.add_parser("stats")
    s.add_argument("--part", choices=["A", "B"])
    s.add_argument("--last", type=int)
    a = ap.parse_args()
    add(a) if a.cmd == "add" else stats(a)


if __name__ == "__main__":
    main()
