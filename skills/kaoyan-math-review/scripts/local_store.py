#!/usr/bin/env python3
"""Maintain the pure-local Math mistake store (authoritative CSV + Markdown + JSON).

Default store directory resolution:
  1. --store-dir CLI flag
  2. KAOYAN_MATH_DATA_DIR environment variable
  3. Active profile.json paths.math_dir
  4. <skill-root>/data

Usage:
  Apply validated manifest (writes rows, bodies, stems, reports, CSVs, index, and readback check):
    python -B scripts/local_store.py --manifest manifest.json [--target-table 数学真题错题复盘记录]
  Save/merge rows:
    python -B scripts/local_store.py --table 数学错题复盘记录=rows.json
  Check missing bodies/stems/reports:
    python -B scripts/local_store.py --check
  Record whole-paper score estimate (or actual score):
    python -B scripts/local_store.py --score 2024 118 126 2026-10-11 --exam 数学二 --basis "选填 70/80，解答 48-56/70" [--real]
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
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


def _resolve_store_dir() -> Path:
    env_dir = os.environ.get("KAOYAN_MATH_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("math_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
    return SKILL_ROOT / "data"


def _now_iso() -> str:
    loaded = _load_active_profile()
    tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai") if loaded else "Asia/Shanghai"
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(tz_name)).isoformat(timespec="seconds")
    except Exception:
        return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


DEFAULT_STORE = _resolve_store_dir()

COLS = [
    "题目", "题号", "题目标识", "卷种", "来源页", "url", "模块", "章节", "题干", "错误类型", "深层错因",
    "核心诊断", "错因机制指纹", "掌握等级", "重复状态", "高价值题", "复盘次数", "最近报告",
    "date:首次复盘:start", "date:首次复盘:is_datetime",
    "date:最近复盘:start", "date:最近复盘:is_datetime",
]
TABLES = ["数学错题复盘记录", "数学真题错题复盘记录", "数学模拟卷错题复盘记录"]
SCORE_FILE = "真题估分.csv"
SCORE_COLS = ["年份", "卷种", "估分下限", "估分上限", "口径", "批改日期", "依据"]
EXAM_ALIASES = {"数一": "数学一", "数二": "数学二", "数三": "数学三"}
HEAD = """# 数学错题库（纯本地）

本目录是数学错题的本地权威库：三张 CSV（普通、真题、模拟卷）保存题号、卷种、错因、诊断、掌握状态、复盘次数与日期；`正文/` 保存每道错题的复盘历史与深讲（`错题/`）、独立纯题干（`题干/`）与复盘报告（`报告/`）。
"""


def key(r):
    return (r.get("题目标识") or "").replace("\\|", "|").strip() or r.get("url") or ""


def body_name(ident):
    """Map question identity to a filesystem-safe Markdown filename."""
    return re.sub(r'[\\/:*?"<>|]', "_", ident.replace("\\|", "|").replace("|", "~")).strip() + ".md"


def report_name(page_id: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", page_id.strip()) + ".md"


def norm_exam(raw: str | None) -> str:
    val = (raw or "").strip()
    if val:
        return EXAM_ALIASES.get(val, val)
    loaded = _load_active_profile()
    if loaded:
        prof_math = ((loaded[0].get("exam_profile") or {}).get("math") or "").strip()
        if prof_math:
            return EXAM_ALIASES.get(prof_math, prof_math)
    return "数学"


def norm_row(r: dict) -> dict:
    out = dict(r)
    if out.get("题目标识"):
        out["题目标识"] = key(out)
    # Map manifest date fields to local CSV schema
    if "首次复盘" in out and not out.get("date:首次复盘:start"):
        out["date:首次复盘:start"] = cell(out.pop("首次复盘"))[:10]
        out["date:首次复盘:is_datetime"] = "0"
    elif "首次复盘" in out:
        out.pop("首次复盘", None)
    if "最近复盘" in out and not out.get("date:最近复盘:start"):
        out["date:最近复盘:start"] = cell(out.pop("最近复盘"))[:10]
        out["date:最近复盘:is_datetime"] = "0"
    elif "最近复盘" in out:
        out.pop("最近复盘", None)
    if isinstance(out.get("深层错因"), list):
        out["深层错因"] = "；".join(str(x) for x in out["深层错因"])
    if isinstance(out.get("高价值题"), bool):
        out["高价值题"] = "true" if out["高价值题"] else "false"
    return {k: v for k, v in out.items() if k in COLS}


def load_rows(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    rows = data["results"] if isinstance(data, dict) else data
    for r in rows:
        if not key(r):
            raise SystemExit(f"{path}: 有一行缺少题目标识和 url，无法合并")
    return [norm_row(r) for r in rows]


def cell(v):
    return "" if v is None else str(v)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as fh:
            tmp = fh.name
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def set_score(root: Path, a):
    y, lo, hi, date_str = a.score
    if not (0 <= float(lo) <= float(hi) <= 150):
        raise SystemExit("估分需满足 0 ≤ 下限 ≤ 上限 ≤ 150")
    exam = norm_exam(a.exam)
    root.mkdir(parents=True, exist_ok=True)
    path = root / SCORE_FILE
    existing = []
    if path.exists():
        for r in csv.DictReader(path.open(encoding="utf-8-sig", newline="")):
            existing.append({
                "年份": r.get("年份", ""),
                "卷种": r.get("卷种") or "数学",
                "估分下限": r.get("估分下限", ""),
                "估分上限": r.get("估分上限", ""),
                "口径": r.get("口径", ""),
                "批改日期": r.get("批改日期", ""),
                "依据": r.get("依据", ""),
            })
    rows = [r for r in existing if not (r["年份"] == y and r["卷种"] == exam)] + [{
        "年份": y,
        "卷种": exam,
        "估分下限": lo,
        "估分上限": hi,
        "口径": "实分" if a.real else "估分",
        "批改日期": date_str,
        "依据": a.basis or "",
    }]
    buf = io.StringIO()
    w = csv.DictWriter(buf, SCORE_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(sorted(rows, key=lambda r: (r["年份"], r["卷种"])))
    _atomic_write_text(path, buf.getvalue())
    print(f"{y} 年 {exam} {'实分' if a.real else '估分'} {lo}–{hi}（已保存本地）")


def _write_store_snapshot(root: Path, snap: dict) -> dict[str, str]:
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
            "| 题号 | 卷种 | 模块 | 章节 | 错误类型 | 掌握等级 | 正文 | 题干 |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n"
            + "".join(
                f"| {cell(r.get('题号'))} | {cell(r.get('卷种')) or '-'} | {cell(r.get('模块'))} | {cell(r.get('章节'))} | "
                f"{cell(r.get('错误类型'))} | {cell(r.get('掌握等级'))} | [复盘](<正文/错题/{body_name(key(r))}>) | "
                + (f"[题干](<正文/题干/{body_name(key(r))}>)" if (root / "正文" / "题干" / body_name(key(r))).is_file() or cell(r.get("题干")) else "-")
                + " |\n"
                for r in t["rows"]
            )
        )
    files["索引.md"] = "".join(index) + "\n"
    root.mkdir(parents=True, exist_ok=True)
    for fn, text in files.items():
        _atomic_write_text(root / fn, text)
    manifest = {
        "files": {fn: hashlib.sha256(text.encode("utf-8")).hexdigest() for fn, text in sorted(files.items())},
        "scope": "local-only",
        "tables": [{"name": t["name"], "records": len(t["rows"])} for t in snap["tables"]],
        "updated_at": _now_iso(),
    }
    _atomic_write_text(root / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return files


def check(root: Path, snap: dict) -> int:
    bad = 0
    for t in snap.get("tables", []):
        for r in t.get("rows", []):
            name = body_name(key(r))
            if not (root / "正文" / "错题" / name).exists():
                print(f"缺正文：{t['name']} {cell(r.get('题目'))} → 正文/错题/{name}")
                bad += 1
            if cell(r.get("题干")) and not (root / "正文" / "题干" / name).exists():
                print(f"缺题干：{t['name']} {cell(r.get('题目'))} → 正文/题干/{name}")
                bad += 1
            rep = cell(r.get("最近报告"))
            if rep and not rep.startswith(("http://", "https://")) and not (root / rep).exists():
                if not (root / "正文" / "报告" / Path(rep).name).exists():
                    print(f"缺报告：{rep}")
                    bad += 1
    print("检查通过" if not bad else f"共 {bad} 项需处理")
    return bad


def apply_manifest(root: Path, manifest_path: Path, default_table: str) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    content = {k: v for k, v in manifest.items() if k != "manifest_hash"}
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if manifest.get("manifest_hash") and manifest.get("manifest_hash") != digest:
        raise SystemExit("manifest_hash 校验失败：manifest 在生成后被篡改")

    snap_path = root / "记录快照.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
    snap["scope"] = "local-only"
    tables = {t["name"]: t for t in snap.get("tables", [])}

    # Build lookup of existing rows across all tables so updates stay in place.
    existing_loc: dict[str, tuple[str, dict]] = {}
    for tname, t in tables.items():
        for r in t.get("rows", []):
            existing_loc[key(r)] = (tname, r)

    body_dir = root / "正文" / "错题"
    stem_dir = root / "正文" / "题干"
    report_dir = root / "正文" / "报告"

    written_bodies: list[Path] = []
    written_stems: list[Path] = []
    written_reports: list[Path] = []

    for op in manifest.get("operations", []):
        kind = op.get("kind")
        expected = op.get("expected") or {}
        if kind in {"row", "transfer"}:
            stable = op.get("stable_key") or key(expected.get("properties") or {})
            if not stable:
                raise SystemExit("manifest row/transfer 操作缺少 stable_key")
            raw_props = dict(expected.get("properties") or {})
            row = norm_row(raw_props)
            if not row.get("题目标识"):
                row["题目标识"] = stable
            tname = existing_loc[stable][0] if stable in existing_loc else default_table
            t = tables.setdefault(tname, {"name": tname, "rows": []})
            if stable in existing_loc and existing_loc[stable][0] == tname:
                target_row = existing_loc[stable][1]
                target_row.update({k: v for k, v in row.items() if not (k == "url" and not v)})
            else:
                t["rows"].append(row)
                existing_loc[stable] = (tname, row)
            # Persist mistake review body idempotently
            bpath = body_dir / body_name(stable)
            btext = str(expected.get("body") or "").rstrip() + "\n"
            _atomic_write_text(bpath, btext)
            written_bodies.append(bpath)
            # Persist pure stem file strictly separately (zero solution/diagnosis)
            stem_val = cell(raw_props.get("题干") or row.get("题干"))
            if stem_val:
                spath = stem_dir / body_name(stable)
                _atomic_write_text(spath, stem_val.rstrip() + "\n")
                written_stems.append(spath)
        elif kind == "summary":
            page_id = op.get("key") or expected.get("page_id") or "summary"
            rpath = report_dir / report_name(str(page_id))
            rtext = str(expected.get("body") or "").rstrip() + "\n"
            _atomic_write_text(rpath, rtext)
            written_reports.append(rpath)

    snap["tables"] = [tables[n] for n in TABLES if n in tables]
    _write_store_snapshot(root, snap)

    # Disk readback verification
    for p in written_bodies + written_stems + written_reports:
        if not p.is_file() or p.stat().st_size == 0:
            raise SystemExit(f"落盘读回失败：{p}")
    saved_snap = json.loads((root / "记录快照.json").read_text(encoding="utf-8"))
    bad = check(root, saved_snap)
    if bad:
        raise SystemExit(f"manifest 落盘后自检发现 {bad} 项问题")
    print(f"MANIFEST APPLIED: rows/transfers={len(written_bodies)} stems={len(written_stems)} reports={len(written_reports)}")


def main():
    ap = argparse.ArgumentParser(description="维护纯本地数学错题库（CSV + Markdown + JSON）")
    ap.add_argument("--manifest", help="应用 review_bundle.py 生成的 manifest.json（原子幂等落盘）")
    ap.add_argument("--target-table", choices=TABLES, default="数学错题复盘记录", help="--manifest 新建行的目标表")
    ap.add_argument("--table", action="append", default=[], help="表名=结果文件，可重复")
    ap.add_argument("--replace", action="store_true", help="整表替换本地记录（仅明确要求时）")
    ap.add_argument("--check", action="store_true", help="检查缺失的正文、题干或报告")
    ap.add_argument("--score", nargs=4, metavar=("年份", "下限", "上限", "批改日期"), help="写入真题整卷估分")
    ap.add_argument("--exam", help="卷种：数学一 / 数学二 / 数学三 / 数学（默认读取 profile.json）")
    ap.add_argument("--basis", help="估分依据，如各题型得分区间")
    ap.add_argument("--real", action="store_true", help="实际得分而非估分")
    ap.add_argument("--store-dir", default=str(DEFAULT_STORE), help="本地错题库目录")
    a = ap.parse_args()

    root = Path(a.store_dir)
    if a.score:
        set_score(root, a)
        return
    if a.manifest:
        apply_manifest(root, Path(a.manifest), a.target_table)
        return

    snap_path = root / "记录快照.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8-sig")) if snap_path.exists() else {"tables": []}
    snap["scope"] = "local-only"

    if a.check:
        raise SystemExit(1 if check(root, snap) else 0)
    if not a.table:
        raise SystemExit("需要 --manifest、--table、--score 或 --check")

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
            by_key = {key(r): norm_row(r) for r in t["rows"]}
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
    _write_store_snapshot(root, snap)


if __name__ == "__main__":
    main()
