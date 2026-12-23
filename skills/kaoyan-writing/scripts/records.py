"""Local practice log for kaoyan-writing. Pure-local CSV, BOM-free UTF-8.

python -X utf8 records.py add --year 2024 --part B --template 5 --words 176 --score 13 \
    --issues "数据事实;句式重复" --focus "先算倍数再选句" [--date 2026-09-30] [--note "..."]
python -X utf8 records.py stats [--part A|B] [--last N]
"""
import argparse
import csv
import datetime
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import timezone, timedelta
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]


PROFILE_STRUCTURE_KEYS = {
    "schema", "paths", "enabled_subjects", "exam_profile", "presets",
    "defaults", "weekly_review", "dashboard", "integrations",
}


def _validate_profile_obj(cfg: object, p: Path, *, explicit: bool) -> dict | None:
    if not isinstance(cfg, dict):
        if explicit:
            raise SystemExit(f"错误：显式指定的配置文件内容必须是 JSON 对象：{p}")
        return None
    if "schema" in cfg and cfg["schema"] not in (None, ""):
        if not (isinstance(cfg["schema"], str) and cfg["schema"].startswith("kaoyan-skills-profile")):
            if explicit:
                raise SystemExit(
                    f"错误：{p} 的 schema 为 {cfg['schema']!r}，属于其他工具产物而非工作区 profile.json；请改传工作区的 profile.json。"
                )
            return None
    is_profile = bool(set(cfg) & PROFILE_STRUCTURE_KEYS)
    if "profile_path" in cfg and not is_profile:
        if explicit:
            raise SystemExit(
                f"错误：{p} 是活动配置指针文件（仅含 profile_path），不是 profile.json。"
                f"请将 KAOYAN_PROFILE 指向 {cfg['profile_path']}，或改用 KAOYAN_PROFILE_POINTER。"
            )
        return None
    if not is_profile:
        if explicit:
            raise SystemExit(f"错误：显式指定的配置文件不是有效的 kaoyan-skills profile.json（缺少配置字段）：{p}")
        return None
    return cfg


def _load_active_profile():
    explicit = (os.environ.get("KAOYAN_PROFILE") or "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise SystemExit(f"错误：显式指定的配置文件不存在：{p}")
        try:
            cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"错误：显式指定的配置文件无法解析：{p}（{exc}）") from exc
        return _validate_profile_obj(cfg, p, explicit=True), p.resolve()
    candidates = [Path.cwd() / "profile.json"]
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
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        valid = _validate_profile_obj(raw, p, explicit=False)
        if valid is not None:
            return valid, p.resolve()
    return None


def _resolve_data_dir() -> Path:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_dir = os.environ.get("KAOYAN_WRITING_DATA_DIR") or os.environ.get("WRITING_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        rel = (cfg.get("paths") or {}).get("writing_dir")
        if rel:
            target = Path(str(rel)).expanduser()
            return target if target.is_absolute() else (prof_path.parent / target).resolve()
        if explicit_prof:
            raise SystemExit(
                f"错误：显式指定的配置文件 {prof_path} 未配置 paths.writing_dir，"
                "拒绝回退到技能目录；请传入目标工作区 profile.json 或设置 KAOYAN_WRITING_DATA_DIR。"
            )
    return SKILL_ROOT / "data"


def _resolve_tz(tz_name: str):
    name = (tz_name or "").strip()
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        pass
    static = {
        "UTC": 0, "ETC/UTC": 0, "GMT": 0,
        "ASIA/SHANGHAI": 8, "ASIA/CHONGQING": 8, "ASIA/HONG_KONG": 8,
        "ASIA/TAIPEI": 8, "ASIA/SINGAPORE": 8, "CST": 8,
        "PACIFIC/KIRITIMATI": 14,
    }
    upper = name.upper()
    if upper in static:
        return timezone(timedelta(hours=static[upper]))
    m = re.fullmatch(r"ETC/GMT([+-])(\d{1,2})", upper)
    if m:
        # POSIX Etc/GMT sign is inverted relative to ISO offset.
        hrs = int(m.group(2)) * (-1 if m.group(1) == "+" else 1)
        return timezone(timedelta(hours=hrs))
    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", upper)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return timezone(timedelta(hours=sign * int(m.group(2)), minutes=sign * int(m.group(3) or "0")))
    return None


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(timezone.utc)


def _today_local() -> datetime.date:
    loaded = _load_active_profile()
    if loaded:
        tz_name = str(loaded[0].get("timezone") or "Asia/Shanghai")
        tz = _resolve_tz(tz_name)
        if tz is not None:
            return _utc_now().astimezone(tz).date()
    return _utc_now().astimezone().date()


DATA_DIR = _resolve_data_dir()
DATA = DATA_DIR / "records.csv"
FIELDS = ["date", "year", "part", "template", "words", "score", "issues", "focus", "note", "source"]
ISSUES = {
    "任务缺项", "结构错位", "数据事实", "格式署名", "倒装虚拟", "槽位词性", "分词主语",
    "主谓时态", "冠词单复数", "拼写", "标签残留", "泛化填空", "论证断裂", "句式重复",
    "字数分段", "表达单调",
}


def _parse_score(raw: str) -> tuple[float, str]:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("分数不能为空")
    if "/" in text:
        parts = text.split("/")
        if len(parts) != 2:
            raise ValueError(f"无法解析分数格式：{text!r}（请使用数字或 X/Y，例如 12 或 12/15）")
        try:
            num = float(parts[0].strip())
            den = float(parts[1].strip())
        except ValueError as exc:
            raise ValueError(f"无法解析分数格式：{text!r}") from exc
        if not (math.isfinite(num) and math.isfinite(den)) or den <= 0 or den > 30:
            raise ValueError(f"分母须在 (0, 30] 范围内：{text!r}")
        if num < 0 or num > den:
            raise ValueError(f"分数须满足 0 <= 得分 <= 满分：{text!r}")
        return num, f"{num:g}"
    try:
        val = float(text)
    except ValueError as exc:
        raise ValueError(f"无法解析分数：{text!r}（请使用数字或 X/Y，例如 12 或 12/15）") from exc
    if not math.isfinite(val) or val < 0 or val > 30:
        raise ValueError(f"分数须在 0 到 30 之间：{text!r}")
    return val, f"{val:g}"


def _load_with_line_no():
    if not DATA.exists():
        return []
    with DATA.open(encoding="utf-8-sig", newline="") as f:
        return list(enumerate(csv.DictReader(f), start=2))


def load():
    return [row for _, row in _load_with_line_no()]


def add(a):
    issues = [i.strip() for i in a.issues.split(";") if i.strip()]
    bad = [i for i in issues if i not in ISSUES]
    if bad:
        raise SystemExit(f"未知问题类型: {bad}；可选: {sorted(ISSUES)}")
    try:
        words = int(str(a.words).strip())
    except ValueError as exc:
        raise SystemExit(f"词数必须是正整数：{a.words!r}") from exc
    if words <= 0:
        raise SystemExit(f"词数必须是正整数：{a.words!r}")
    raw_score = str(a.score).strip()
    try:
        _, norm_score = _parse_score(raw_score)
    except ValueError as exc:
        raise SystemExit(f"无效估分：{exc}") from exc
    rows = load()
    past = Counter(i for r in rows for i in r["issues"].split(";") if i)
    DATA.parent.mkdir(parents=True, exist_ok=True)
    new = not DATA.exists()
    with DATA.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow({
            "date": a.date or _today_local().isoformat(),
            "year": a.year,
            "part": a.part,
            "template": a.template,
            "words": str(words),
            "score": norm_score,
            "issues": ";".join(issues),
            "focus": a.focus,
            "note": a.note or "",
            "source": a.source or "",
        })
    print("已记录。")
    if "/" in raw_score:
        print(f"  已将估分 {raw_score} 规范化为 {norm_score}")
    for i in issues:
        if past[i]:
            print(f"  重复问题: {i}（此前 {past[i]} 次，本次第 {past[i] + 1} 次）")


def stats(a):
    indexed = [(ln, r) for ln, r in _load_with_line_no() if not a.part or r["part"] == a.part]
    indexed = indexed[-a.last:] if a.last else indexed
    if not indexed:
        print("暂无记录。")
        return
    rows = [r for _, r in indexed]
    print(f"篇数: {len(rows)}")
    for part in "AB":
        s = []
        for ln, r in indexed:
            if r["part"] != part or not (r.get("score") or "").strip():
                continue
            try:
                val, _ = _parse_score(r["score"])
                s.append(val)
            except ValueError:
                print(f"警告：records.csv 第 {ln} 行 score={r['score']!r} 无效，已跳过该行估分统计", file=sys.stderr)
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
