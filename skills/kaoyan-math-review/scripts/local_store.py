#!/usr/bin/env python3
"""Maintain the pure-local Math mistake store (authoritative CSV + Markdown + JSON).

Default store directory: <KAOYAN_MATH_DATA_DIR> or <skill-root>/data.
Override per invocation with --store-dir <path>.

Usage:
  Save/merge rows:
    python -X utf8 scripts/local_store.py --table 数学错题复盘记录=rows.json
  Check missing bodies/reports:
    python -X utf8 scripts/local_store.py --check
  Record whole-paper score estimate (or actual score):
    python -X utf8 scripts/local_store.py --score 2024 118 126 2026-10-11 --basis "选填 70/80，解答 48-56/70" [--real]
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STORE = Path(os.environ.get("KAOYAN_MATH_DATA_DIR", SKILL_ROOT / "data"))

COLS = [
    "题目", "题号", "题目标识", "来源页", "url", "模块", "章节", "错误类型", "深层错因",
    "核心诊断", "错因机制指纹", "掌握等级", "重复状态", "高价值题", "复盘次数", "最近报告",
    "date:首次复盘:start", "date:首次复盘:is_datetime",
    "date:最近复盘:start", "date:最近复盘:is_datetime",
]
TABLES = ["数学错题复盘记录", "数学真题错题复盘记录", "数学模拟卷错题复盘记录"]
SCORE_FILE = "真题估分.csv"
SCORE_COLS = ["年份", "估分下限", "估分上限", "口径", "批改日期", "依据"]
HEAD = """# 数学错题库（纯本地）

本目录是数学错题的本地权威库：三张 CSV（普通、真题、模拟卷）保存题号、错因、诊断、掌握状态、复盘次数与日期；`正文/` 保存每道错题的复盘历史与深讲（`错题/`）、复盘报告（`报告/`）和题干来源页（`来源页/`）。
"""


def key(r):
    return (r.get("题目标识") or "").replace("\\|", "|").strip() or r.get("url") or ""


def body_name(ident):
    """Map question identity to a filesystem-safe Markdown filename."""
    return re.sub(r'[\\/:*?"<>|]', "_", ident.replace("\\|", "|").replace("|", "~")).strip() + ".md"


def norm(r):
    if r.get("题目标识"):
        r["题目标识"] = key(r)
    return r


def load_rows(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    rows = data["results"] if isinstance(data, dict) else data
    for r in rows:
        if not key(r):
            raise SystemExit(f"{path}: 有一行缺少题目标识和 url，无法合并")
    return [norm({k: v for k, v in r.items() if k in COLS}) for r in rows]


def cell(v):
    return "" if v is None else str(v)


def set_score(root: Path, a):
    y, lo, hi, date_str = a.score
    if not (0 <= float(lo) <= float(hi) <= 150):
        raise SystemExit("估分需满足 0 ≤ 下限 ≤ 上限 ≤ 150")
    root.mkdir(parents=True, exist_ok=True)
    path = root / SCORE_FILE
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline=""))) if path.exists() else []
    rows = [r for r in rows if r["年份"] != y] + [{
        "年份": y,
        "估分下限": lo,
        "估分上限": hi,
        "口径": "实分" if a.real else "估分",
        "批改日期": date_str,
        "依据": a.basis or "",
    }]
    buf = io.StringIO()
    w = csv.DictWriter(buf, SCORE_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(sorted(rows, key=lambda r: r["年份"]))
    path.write_text(buf.getvalue(), encoding="utf-8", newline="")
    print(f"{y} 年{'实分' if a.real else '估分'} {lo}–{hi}（已保存本地）")


def check(root: Path, snap: dict) -> int:
    bad = 0
    for t in snap.get("tables", []):
        for r in t.get("rows", []):
            name = body_name(key(r))
            if not (root / "正文" / "错题" / name).exists():
                print(f"缺正文：{t['name']} {cell(r.get('题目'))} → 正文/错题/{name}")
                bad += 1
            rep = cell(r.get("最近报告"))
            if rep and not rep.startswith(("http://", "https://")) and not (root / rep).exists():
                if not (root / "正文" / "报告" / Path(rep).name).exists():
                    print(f"缺报告：{rep}")
                    bad += 1
    print("检查通过" if not bad else f"共 {bad} 项需处理")
    return bad


def main():
    ap = argparse.ArgumentParser(description="维护纯本地数学错题库（CSV + Markdown + JSON）")
    ap.add_argument("--table", action="append", default=[], help="表名=结果文件，可重复")
    ap.add_argument("--replace", action="store_true", help="整表替换本地记录（仅明确要求时）")
    ap.add_argument("--check", action="store_true", help="检查缺失的正文或报告")
    ap.add_argument("--score", nargs=4, metavar=("年份", "下限", "上限", "批改日期"), help="写入真题整卷估分")
    ap.add_argument("--basis", help="估分依据，如各题型得分区间")
    ap.add_argument("--real", action="store_true", help="实际得分而非估分")
    ap.add_argument("--store-dir", default=str(DEFAULT_STORE), help="本地错题库目录")
    a = ap.parse_args()

    root = Path(a.store_dir)
    if a.score:
        set_score(root, a)
        return

    snap_path = root / "记录快照.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
    snap["scope"] = "local-only"

    if a.check:
        raise SystemExit(1 if check(root, snap) else 0)
    if not a.table:
        raise SystemExit("需要 --table、--score 或 --check")

    tables = {t["name"]: t for t in snap.get("tables", [])}
    incoming: dict[str, list[dict]] = {}
    for spec in a.table:
        name, _, path = spec.partition("=")
        if name not in TABLES:
            raise SystemExit(f"未知表：{name}；可选：{', '.join(TABLES)}")
        incoming.setdefault(name, []).extend(load_rows(path))

    for name, new in incoming.items():
        t = tables.setdefault(name, {"name": name, "rows": []})
        if a.replace:
            t["rows"] = list({key(r): r for r in new}.values())
        else:
            by_key = {key(r): norm(r) for r in t["rows"]}
            t["rows"] = list(by_key.values())
            for r in new:
                old = by_key.get(key(r))
                if old is None:
                    t["rows"].append(r)
                    by_key[key(r)] = r
                else:
                    old.update({k: v for k, v in r.items() if not (k == "url" and not v)})
        print(f"{name}: {'替换为' if a.replace else '合并后'} {len(t['rows'])} 条（本次 {len(new)} 条）")

    snap["tables"] = [tables[n] for n in TABLES if n in tables]
    files = {"记录快照.json": json.dumps(snap, ensure_ascii=False, indent=2) + "\n"}
    index = [HEAD]
    for t in snap["tables"]:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(COLS)
        for r in t["rows"]:
            w.writerow([cell(r.get(c)) for c in COLS])
        files[t["name"] + ".csv"] = buf.getvalue()
        index.append(
            f"\n## {t['name']}\n\n共 {len(t['rows'])} 条。[打开表格]({t['name']}.csv)\n\n"
            "| 题号 | 章节 | 错误类型 | 掌握等级 | 正文 |\n| --- | --- | --- | --- | --- |\n"
            + "".join(
                f"| {cell(r.get('题号'))} | {cell(r.get('章节'))} | {cell(r.get('错误类型'))} | "
                f"{cell(r.get('掌握等级'))} | [本地](<正文/错题/{body_name(key(r))}>) |\n"
                for r in t["rows"]
            )
        )
    files["索引.md"] = "".join(index) + "\n"

    root.mkdir(parents=True, exist_ok=True)
    for fn, text in files.items():
        (root / fn).write_text(text, encoding="utf-8", newline="")

    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    manifest = {
        "files": {fn: hashlib.sha256(text.encode("utf-8")).hexdigest() for fn, text in sorted(files.items())},
        "scope": "local-only",
        "tables": [{"name": t["name"], "records": len(t["rows"])} for t in snap["tables"]],
        "updated_at": now,
    }
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
