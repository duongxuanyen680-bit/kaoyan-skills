"""Validate Math question annotations and print score-normalized summaries; no source writes.

Usage:
  python -B scripts/summarize_csv.py [csv_path] [--relaxed]

CSV resolution order when csv_path is omitted:
  1. KAOYAN_MATH_INDEX_CSV environment variable
  2. Active profile.json presets.math_index
  3. Repo preset presets/math/math2-2009-2025/question-index-2009-2025.csv
     (ONLY when active profile does not specify a non-Math-II exam)
  4. Legacy local references/presets/math2/question-index-2009-2025.csv
Pass --relaxed for Math I, Math III, subsets, or custom chapter schemas.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1] if len(SKILL_ROOT.parents) >= 2 else SKILL_ROOT
REPO_PRESET_CSV = REPO_ROOT / "presets/math/math2-2009-2025/question-index-2009-2025.csv"
LEGACY_LOCAL_CSV = SKILL_ROOT / "references/presets/math2/question-index-2009-2025.csv"
# >>> SHARED: exam_aliases >>>
MATH_EXAM_ALIASES = {"数一": "数学一", "数二": "数学二", "数三": "数学三"}
EN_EXAM_ALIASES = {
    "en1": "en1", "英语一": "en1", "英一": "en1", "201": "en1",
    "en2": "en2", "英语二": "en2", "英二": "en2", "204": "en2",
}
MATH_MODULE_ALIASES = {
    "高数": "高等数学",
    "微积分": "高等数学",
    "高等数学": "高等数学",
    "线代": "线性代数",
    "线性代数": "线性代数",
    "概率": "概率论与数理统计",
    "概率论": "概率论与数理统计",
    "概率统计": "概率论与数理统计",
    "概率论与数理统计": "概率论与数理统计",
}


def _canon_math_exam(raw: str) -> str:
    val = (raw or "").strip()
    return MATH_EXAM_ALIASES.get(val, val)


def _canon_en_exam(raw: str) -> str:
    val = (raw or "").strip()
    return EN_EXAM_ALIASES.get(val) or EN_EXAM_ALIASES.get(val.lower()) or val


def _canon_math_module(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return "其他数学"
    if val in MATH_MODULE_ALIASES:
        return MATH_MODULE_ALIASES[val]
    if "概率" in val or "统计" in val:
        return "概率论与数理统计"
    if "线" in val:
        return "线性代数"
    if "高" in val or "微积分" in val:
        return "高等数学"
    return val
# <<< SHARED: exam_aliases <<<


# >>> SHARED: profile_validation >>>
PROFILE_STRUCTURE_KEYS = {
    "schema", "paths", "enabled_subjects", "exam_profile", "presets",
    "defaults", "weekly_review", "dashboard", "integrations",
}
_PROFILE_DICT_KEYS = (
    "paths", "presets", "exam_profile", "defaults",
    "weekly_review", "dashboard", "integrations",
)


def _validate_profile_obj(
    cfg: object,
    p: Path,
    *,
    explicit: bool,
    error_cls: type[BaseException] = SystemExit,
) -> dict | None:
    if not isinstance(cfg, dict):
        if explicit:
            raise error_cls(f"错误：显式指定的配置文件内容必须是 JSON 对象：{p}")
        return None
    if "schema" in cfg and cfg["schema"] not in (None, ""):
        if not (isinstance(cfg["schema"], str) and cfg["schema"].startswith("kaoyan-skills-profile")):
            if explicit:
                raise error_cls(
                    f"错误：{p} 的 schema 为 {cfg['schema']!r}，属于其他工具产物而非工作区 profile.json；请改传工作区的 profile.json。"
                )
            return None
    is_profile = bool(set(cfg) & PROFILE_STRUCTURE_KEYS)
    if "profile_path" in cfg and not is_profile:
        if explicit:
            raise error_cls(
                f"错误：{p} 是活动配置指针文件（仅含 profile_path），不是 profile.json。"
                f"请将 KAOYAN_PROFILE 指向 {cfg['profile_path']}，或改用 KAOYAN_PROFILE_POINTER。"
            )
        return None
    if not is_profile:
        if explicit:
            raise error_cls(f"错误：显式指定的配置文件不是有效的 kaoyan-skills profile.json（缺少配置字段）：{p}")
        return None
    for k in _PROFILE_DICT_KEYS:
        val = cfg.get(k)
        if val is not None and not isinstance(val, dict):
            if explicit:
                raise error_cls(f"错误：配置文件 {p} 的 {k} 字段必须是 JSON 对象，当前为 {type(val).__name__}")
            return None
    es = cfg.get("enabled_subjects")
    if es is not None and not isinstance(es, list):
        if explicit:
            raise error_cls(f"错误：配置文件 {p} 的 enabled_subjects 字段必须是列表，当前为 {type(es).__name__}")
        return None
    return cfg
# <<< SHARED: profile_validation <<<


# >>> SHARED: profile_discovery >>>
def _default_pointer_path() -> Path:
    pointer_env = (os.environ.get("KAOYAN_PROFILE_POINTER") or "").strip()
    return (
        Path(pointer_env).expanduser()
        if pointer_env
        else Path.home() / ".config/kaoyan-skills/active-profile.json"
    )


def _load_profile_with_origin(
    explicit_path: str | None = None,
    *,
    strict_explicit: bool = True,
    error_cls: type[BaseException] = SystemExit,
) -> tuple[dict | None, Path | None, str]:
    cli_raw = (explicit_path or "").strip() if explicit_path is not None else ""
    env_raw = (os.environ.get("KAOYAN_PROFILE") or "").strip()
    target_raw = cli_raw or env_raw
    if target_raw:
        origin = "cli" if cli_raw else "env"
        label = "命令行 --config" if cli_raw else "环境变量 KAOYAN_PROFILE"
        p = Path(target_raw).expanduser()
        if not p.is_file():
            if strict_explicit:
                raise error_cls(f"错误：显式指定的配置文件不存在：{p}")
            return None, None, "none"
        try:
            cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            if strict_explicit:
                raise error_cls(f"错误：{label}无法解析：{p}（{exc}）") from exc
            return None, None, "none"
        valid = _validate_profile_obj(cfg, p, explicit=strict_explicit, error_cls=error_cls)
        if valid is None:
            return None, None, "none"
        return valid, p.resolve(), origin

    candidates: list[tuple[Path, str]] = [(Path.cwd() / "profile.json", "cwd")]
    pointer = _default_pointer_path()
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and data.get("profile_path"):
                candidates.append((Path(str(data["profile_path"])).expanduser(), "pointer"))
        except (OSError, json.JSONDecodeError):
            pass

    seen: set[Path] = set()
    for p, origin in candidates:
        if not p.is_file():
            continue
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        try:
            raw = json.loads(rp.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        valid = _validate_profile_obj(raw, rp, explicit=False, error_cls=error_cls)
        if valid is not None:
            return valid, rp, origin
    return None, None, "none"


def _load_active_profile(
    *,
    strict_explicit: bool = True,
    error_cls: type[BaseException] = SystemExit,
) -> tuple[dict, Path] | None:
    cfg, path, _ = _load_profile_with_origin(
        None,
        strict_explicit=strict_explicit,
        error_cls=error_cls,
    )
    if cfg is None or path is None:
        return None
    return cfg, path
# <<< SHARED: profile_discovery <<<


def resolve_default_csv() -> tuple[Path | None, str, str | None]:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    loaded_explicit = _load_active_profile() if explicit_prof else None
    env_csv = os.environ.get("KAOYAN_MATH_INDEX_CSV")
    if env_csv:
        return Path(env_csv).expanduser(), "env", None
    loaded = loaded_explicit if explicit_prof else _load_active_profile()
    if loaded:
        cfg, prof_path = loaded
        val = (cfg.get("presets") or {}).get("math_index")
        if val:
            target = Path(str(val)).expanduser()
            resolved = target if target.is_absolute() else (prof_path.parent / target).resolve()
            return resolved, "profile", None
        raw_exam = (cfg.get("exam_profile") or {}).get("math")
        math_exam = MATH_EXAM_ALIASES.get(str(raw_exam).strip(), str(raw_exam).strip()) if raw_exam else None
        enabled = cfg.get("enabled_subjects")
        math_disabled = math_exam is None and isinstance(enabled, list) and "math" not in enabled
        if (math_exam and math_exam != "数学二") or math_disabled:
            label = math_exam or "未启用数学"
            return (
                None,
                "blocked-exam-mismatch",
                f"当前活动配置卷种为 {label} 且未配置 presets.math_index，禁止回退到数学二预设。"
                "请显式传入自建 CSV（加 --relaxed）、设置 KAOYAN_MATH_INDEX_CSV，或在 profile.json 中配置 presets.math_index。",
            )
    if REPO_PRESET_CSV.is_file():
        return REPO_PRESET_CSV, "repo-math2-preset", None
    if LEGACY_LOCAL_CSV.is_file():
        return LEGACY_LOCAL_CSV, "local-math2-preset", None
    return None, "missing", None

CHAPTERS = ['一 函数、极限与连续', '二 一元函数微分学', '三 微分中值定理与证明',
            '四 一元函数积分学', '五 定积分的应用', '六 多元函数微分学', '七 二重积分',
            '八 常微分方程', '九 行列式', '十 矩阵', '十一 向量组', '十二 线性方程组',
            '十三 特征值、特征向量与相似', '十四 二次型']
ANGLES = ['直接计算', '逆向求参', '概念辨析/反例', '图形与几何意义', '证明', '实际应用/建模', '多章综合']
LINEAR_ALGEBRA = {'行列式', '矩阵', '向量组', '线性方程组', '特征值与相似', '二次型'}
SHAPE = {'单调性、极值与最值', '凹凸性与拐点', '极值与拐点', '凹凸性与渐近线', '渐近线', '曲率', '方程根的个数'}
MAINLINES = ['1 局部阶与可导', '2 微分方程', '3 二重积分', '4 多元微分', '5 证明', '6 线性代数',
             '7 一元函数性态', '8 积分的几何物理应用', '其余计算工具']


def mainline(row):
    """Primary mainline per references/mainline-map.md, from the first two knowledge-point levels."""
    a, b = (row['知识点'].split(' > ') + [''])[:2]
    if a == '极限与连续' or (a == '一元微分' and b == '导数定义与可导性'):
        return MAINLINES[0]
    if a == '一元微分' and b in SHAPE:
        return MAINLINES[6]
    if a in LINEAR_ALGEBRA:
        return MAINLINES[5]
    return {'微分方程': MAINLINES[1], '二重积分': MAINLINES[2], '多元微分': MAINLINES[3],
            '中值定理与证明': MAINLINES[4], '积分应用': MAINLINES[7]}.get(a, MAINLINES[8])


FIELDS = ['年份', '题号', '题型', '分值', '主章节', '涉及章节', '知识点', '考查角度', '核心方法',
          '难度', '计算量', '陷阱/易错', '同源题', '对应公式手册小节']


def summarize(path, relaxed=False, source_origin="cli"):
    path = Path(path)
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not relaxed and reader.fieldnames != FIELDS:
            raise ValueError('CSV 表头与逐题标注口径不一致（自定义表头请加 --relaxed）')
        rows = list(reader)
    if not rows:
        raise ValueError('CSV 没有题目')
    for idx, row in enumerate(rows, start=2):
        if None in row or any(v is None for v in row.values()):
            raise ValueError(f'第 {idx} 行列数与表头不一致')
    if relaxed:
        required = {'年份', '题号', '分值', '主章节', '知识点', '考查角度'}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f'--relaxed 模式仍需包含字段：{sorted(missing)}')
        chap_pts = Counter()
        topic_pts = Counter()
        angle_pts = Counter()
        by_year = Counter()
        total = 0.0
        year_set: set[int] = set()
        for idx, r in enumerate(rows, start=2):
            try:
                yr = int(r['年份'].strip())
            except ValueError as exc:
                raise ValueError(f'第 {idx} 行 年份 不是有效整数：{r["年份"]!r}') from exc
            try:
                pts = float(r['分值'].strip())
            except ValueError as exc:
                raise ValueError(f'第 {idx} 行 分值 不是有效数字：{r["分值"]!r}') from exc
            if not math.isfinite(pts) or pts <= 0:
                raise ValueError(f'第 {idx} 行 分值 必须是有限正数：{r["分值"]!r}')
            year_set.add(yr)
            total += pts
            chap_pts[r['主章节']] += pts
            topic_pts[' > '.join(r['知识点'].split(' > ')[:2])] += pts
            angle_pts[r['考查角度']] += pts
            by_year[yr] += pts
        years = sorted(year_set)
        return {
            'mode': 'relaxed',
            'source_csv': str(path),
            'source_origin': source_origin,
            'questions': len(rows),
            'points': total,
            'observed_years': years,
            'annual_points': {str(y): by_year[y] for y in years},
            'chapter_points': dict(chap_pts.most_common()),
            'topic_points': dict(topic_pts.most_common()),
            'angle_points': dict(angle_pts.most_common()),
            'scope_note': 'relaxed 模式按已提供行汇总，未执行数二固定章节枚举或 150 分满卷断言。',
        }
    indexed = {}
    for idx, row in enumerate(rows, start=2):
        for field in ['年份', '题号', '分值', '难度']:
            try:
                row[field] = int(row[field].strip())
            except ValueError as exc:
                raise ValueError(f'第 {idx} 行 {field} 不是有效整数：{row[field]!r}') from exc
        key = f"{row['年份']}-{row['题号']}"
        if key in indexed:
            raise ValueError(f'题号重复：{key}')
        indexed[key] = row
        if row['主章节'] not in CHAPTERS or row['考查角度'] not in ANGLES:
            raise ValueError(f'章节或考查角度无效：{key}')
        if row['题型'] not in ['选择题', '填空题', '解答题'] or row['计算量'] not in ['低', '中', '高']:
            raise ValueError(f'题型或计算量无效：{key}')
        if row['难度'] not in range(1, 6) or row['分值'] <= 0:
            raise ValueError(f'难度或分值无效：{key}')
        involved = row['涉及章节'].split(';')
        if row['主章节'] not in involved or any(c not in CHAPTERS for c in involved):
            raise ValueError(f'涉及章节无效：{key}')
    years = sorted({r['年份'] for r in rows})
    annual = []
    for year in years:
        rr = [r for r in rows if r['年份'] == year]
        if sorted(r['题号'] for r in rr) != list(range(1, len(rr) + 1)) or sum(r['分值'] for r in rr) != 150:
            raise ValueError(f'题号缺失或总分不为150：{year}')
        if 2009 <= year <= 2025:
            count, mc, small_score = (23, 8, 4) if year <= 2020 else (22, 10, 5)
            if len(rr) != count:
                raise ValueError(f'基准年份题数错误：{year}')
            for r in rr:
                expected = '选择题' if r['题号'] <= mc else '填空题' if r['题号'] <= mc + 6 else '解答题'
                if r['题型'] != expected or (expected != '解答题' and r['分值'] != small_score):
                    raise ValueError(f'基准题型或短题分值错误：{year}-{r["题号"]}')
        annual.append({'year': year, 'questions': len(rr), 'points': 150})
    for key, row in indexed.items():
        for ref in filter(None, row['同源题'].split(';')):
            if ref not in indexed or indexed[ref]['年份'] >= row['年份']:
                raise ValueError(f'同源引用不存在或非更早年份：{key} -> {ref}')
    phases = []
    # 保留 2009—2025 的基准观察窗口；结构未核可比性的新年份单列，避免漏计或改变旧分母。
    windows = [(2009, 2014), (2015, 2020), (2021, 2025)]
    extra_years = [year for year in years if not 2009 <= year <= 2025]
    windows.extend((year, year) for year in extra_years)
    for start, end in sorted(windows):
        rr = [r for r in rows if start <= r['年份'] <= end]
        if not rr:
            continue
        denominator = sum(r['分值'] for r in rr)
        phases.append({'years': [start, end], 'observed_years': sorted({r['年份'] for r in rr}),
                       'points': denominator,
                       'chapter_score_share': {c: sum(r['分值'] for r in rr if r['主章节'] == c) / denominator for c in CHAPTERS},
                       'mainline_score_share': {m: sum(r['分值'] for r in rr if mainline(r) == m) / denominator for m in MAINLINES}})
    total = sum(r['分值'] for r in rows)
    topics = Counter()
    for r in rows:
        topics[' > '.join(r['知识点'].split(' > ')[:2])] += r['分值']
    result = {'source_csv': str(path), 'source_origin': source_origin,
            'questions': len(rows), 'points': total, 'annual': annual, 'phases': phases,
            'chapter_points': {c: sum(r['分值'] for r in rows if r['主章节'] == c) for c in CHAPTERS},
            'mainline_questions': {m: sum(mainline(r) == m for r in rows) for m in MAINLINES},
            'topic_points': dict(topics.most_common()),
            'angle_points': {a: sum(r['分值'] for r in rows if r['考查角度'] == a) for a in ANGLES},
            'hard_questions_subjective': sum(r['难度'] >= 4 for r in rows)}
    if years != list(range(2009, 2026)):
        result['scope_note'] = ('各窗口仅统计 observed_years 中的已提供年份，缺年不视为未考。'
                                '2009—2025 以外的年份各自单列，未按历史基准校验题型结构。')
    return result


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='统计考研数学真题逐题标注 CSV')
    ap.add_argument('csv_path', nargs='?', default=None, help='逐题标注 CSV 路径（缺省依次读环境变量、profile.json 与仓库预设）')
    ap.add_argument('--relaxed', action='store_true', help='宽松模式：支持数一、数三、子集或自定义章节表')
    args = ap.parse_args()
    if args.csv_path:
        target, source_origin, err_msg = Path(args.csv_path), "cli", None
    else:
        target, source_origin, err_msg = resolve_default_csv()
    if err_msg:
        print(f'ERROR: {err_msg}', file=sys.stderr)
        return 2
    if target is None or not target.is_file():
        print('ERROR: 未找到逐题标注 CSV。请显式传入路径、设置 KAOYAN_MATH_INDEX_CSV，或在 profile.json 中配置 presets.math_index。', file=sys.stderr)
        return 2
    try:
        result = summarize(target, relaxed=args.relaxed, source_origin=source_origin)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
