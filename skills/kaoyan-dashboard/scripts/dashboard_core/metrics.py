"""Unified dashboard view-model builder with single-source member traceability."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from .config import clean

SUBJECT_META: dict[str, dict[str, str]] = {
    "math": {"label": "数学", "short": "数", "color_var": "--math", "skill": "kaoyan-math-review"},
    "vocab": {"label": "难词", "short": "词", "color_var": "--vocab", "skill": "kaoyan-vocab"},
    "reading": {"label": "阅读与翻译", "short": "阅", "color_var": "--eng", "skill": "kaoyan-reading"},
    "writing": {"label": "写作", "short": "写", "color_var": "--writing", "skill": "kaoyan-writing"},
    "politics": {"label": "政治选择题", "short": "政", "color_var": "--pol", "skill": "kaoyan-politics"},
    "major": {"label": "专业课背诵", "short": "专", "color_var": "--major", "skill": "kaoyan-major-recite"},
}


def _bar_list(groups: dict[str, list[str]], denominator: int, unit: str, *, limit: int = 8) -> list[dict[str, Any]]:
    ranked = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:limit]
    return [
        {
            "label": label,
            "count": len(mids),
            "denominator": denominator,
            "ratio": round(len(mids) / denominator, 4) if denominator > 0 else 0.0,
            "unit": unit,
            "members": mids,
        }
        for label, mids in ranked
    ]


def _sort_by_date(rows: list[dict[str, Any]], date_key: str = "date") -> list[dict[str, Any]]:
    return [r for _, _, r in sorted(((clean(r.get(date_key))[:10], idx, r) for idx, r in enumerate(rows)), key=lambda t: (t[0], t[1]))]


def _latest_by_date(rows: list[dict[str, Any]], date_key: str = "date") -> dict[str, Any] | None:
    if not rows:
        return None
    return max(((clean(r.get(date_key))[:10], idx, r) for idx, r in enumerate(rows)), key=lambda t: (t[0], t[1]))[2]


def _build_activity(all_events: list[dict[str, Any]], as_of: date, enabled_subjects: list[str]) -> dict[str, Any]:
    by_day_subjs: dict[str, set[str]] = defaultdict(set)
    enabled_set = set(enabled_subjects)
    for ev in all_events:
        d = clean(ev.get("date"))[:10]
        s = clean(ev.get("subject"))
        if not d or (s != "weekly" and s not in enabled_set):
            continue
        by_day_subjs[d].add(s)

    # 20-week heatmap ending at as_of (aligned to Monday start for clean columns).
    start_week = as_of - timedelta(days=as_of.weekday() + 19 * 7)
    heat: list[dict[str, Any]] = []
    cur = start_week
    while cur <= as_of:
        ds = cur.isoformat()
        subjs = sorted(by_day_subjs.get(ds, set()))
        heat.append({"date": ds, "count": len(subjs), "subjects": subjs})
        cur += timedelta(days=1)

    # Streaks: allow today empty without breaking yesterday's active streak.
    active_days = {d for d, sset in by_day_subjs.items() if sset}
    streak = 0
    probe = as_of
    if probe.isoformat() not in active_days:
        probe -= timedelta(days=1)
    while probe.isoformat() in active_days:
        streak += 1
        probe -= timedelta(days=1)

    longest = 0
    run = 0
    prev_d: date | None = None
    for ds in sorted(active_days):
        try:
            dd = date.fromisoformat(ds)
        except ValueError:
            continue
        if prev_d is not None and (dd - prev_d).days == 1:
            run += 1
        else:
            run = 1
        longest = max(longest, run)
        prev_d = dd

    last7 = as_of - timedelta(days=6)
    last30 = as_of - timedelta(days=29)
    days_last7 = sum(1 for ds in active_days if last7.isoformat() <= ds <= as_of.isoformat())
    days_last30 = sum(1 for ds in active_days if last30.isoformat() <= ds <= as_of.isoformat())
    return {
        "heatmap": heat,
        "streak": streak,
        "longest_streak": longest,
        "days_last7": days_last7,
        "days_last30": days_last30,
        "max_subjects": max(1, len(enabled_subjects)),
    }


def _subject_daily_series(events: list[dict[str, Any]], as_of: date, days: int = 14) -> list[dict[str, Any]]:
    counts = Counter(clean(ev.get("date"))[:10] for ev in events if clean(ev.get("date")))
    out = []
    for i in range(days - 1, -1, -1):
        ds = (as_of - timedelta(days=i)).isoformat()
        out.append({"date": ds, "count": counts.get(ds, 0)})
    return out


def build_view_model(cfg: dict[str, Any], loaded: dict[str, dict[str, Any]], weekly: dict[str, Any]) -> dict[str, Any]:
    as_of: date = cfg["as_of"]
    enabled: list[str] = cfg["enabled_subjects"]
    warnings: list[str] = []
    if cfg.get("weekly_conflicts"):
        warnings.append(
            f"周练配置 weekly_review.enabled_modules 引用了未启用科目：{','.join(cfg['weekly_conflicts'])}（看板不会扩大读取范围）。"
        )

    tables: dict[str, list[dict[str, Any]]] = {}
    cards: list[dict[str, Any]] = []
    today_plan: list[dict[str, Any]] = []
    today_due: list[dict[str, Any]] = []
    today_suggested: list[dict[str, Any]] = []
    radar: list[dict[str, Any]] = []
    weaknesses: dict[str, dict[str, Any]] = {}
    trends_subjects: list[dict[str, Any]] = []
    all_events: list[dict[str, Any]] = []
    subject_status: dict[str, str] = {}
    reports_for_res: list[dict[str, Any]] = []

    for subj in enabled:
        res = loaded[subj]
        items = res["items"]
        status = res["status"]
        subject_status[subj] = status
        tables[subj] = items
        warnings.extend(res["warnings"])
        all_events.extend(res["events"])
        meta = SUBJECT_META[subj]

        if subj == "math":
            need_ids = [it["id"] for it in items if it["needs_review"]]
            rep_ids = [it["id"] for it in items if it["recurrence"] == "仍在重复"]
            d_ids = [it["id"] for it in items if it["status"].startswith("D")]
            a_ids = [it["id"] for it in items if it["status"].startswith("A")]
            scores = _sort_by_date(res["meta"].get("scores") or [])
            for rep in res["meta"].get("reports") or []:
                reports_for_res.append({"subject": "math", "label": f"数学报告 · {rep['label']}", "rel_path": rep["rel_path"], "body": rep["body"]})

            lines = []
            if status == "ok":
                lines.append({"k": "待攻克", "v": f"{len(need_ids)} 题（D 级 {len(d_ids)} / 重复 {len(rep_ids)}，有重叠）", "members": need_ids})
                lines.append({"k": "已掌握", "v": f"{len(a_ids)} / {len(items)} 题（A 级）", "members": a_ids})
                if scores:
                    latest_s = _latest_by_date(scores)
                    assert latest_s is not None
                    lines.append({"k": "最近估分", "v": f"{latest_s['year']} {latest_s['exam']} {latest_s['low']:g}–{latest_s['high']:g}（{latest_s['kind']}）", "members": []})
                else:
                    lines.append({"k": "模块分布", "v": " / ".join(f"{k} {v}" for k, v in Counter(it["module"] for it in items).most_common(3)), "members": []})
                if need_ids:
                    today_suggested.append({"id": "sug-math", "subject": "math", "label": f"数学建议复盘 {len(need_ids)} 题", "reason": "C/D 级或仍在重复", "members": need_ids, "handoff": "按优先级挑 2 道数学待攻克题开始二刷，先出纯题干不剧透。"})
                    radar.append({"subject": "math", "label": "数学待攻克（C/D 或重复）", "count": len(need_ids), "unit": "题", "members": need_ids})
                # Weaknesses by error_type and deep_causes.
                by_err: dict[str, list[str]] = defaultdict(list)
                by_chap: dict[str, list[str]] = defaultdict(list)
                for it in items:
                    if it["error_type"]:
                        by_err[it["error_type"]].append(it["id"])
                    if it["needs_review"] and it["chapter"]:
                        by_chap[it["chapter"]].append(it["id"])
                denom_err = sum(1 for it in items if it["error_type"])
                weaknesses["math"] = {
                    "label": "数学",
                    "groups": [
                        {"title": "错误类型构成", "note": f"已归因 {denom_err} 题（当前存量）", "bars": _bar_list(by_err, denom_err, "题")},
                        {"title": "待攻克章节分布", "note": f"共 {len(need_ids)} 题", "bars": _bar_list(by_chap, len(need_ids), "题")},
                    ],
                }
                trends_subjects.append(
                    {
                        "subject": "math",
                        "label": "数学快照日期分布",
                        "note": "仅反映当前快照中的首次/最近复盘日，非完整历史尝试流",
                        "unit": "题",
                        "series": _subject_daily_series(res["events"], as_of, 14),
                        "scores": scores,
                    }
                )
            cards.append(
                {
                    "subject": "math",
                    "label": meta["label"] + (f" · {cfg['exam_profile']['math']}" if cfg["exam_profile"].get("math") else ""),
                    "short": meta["short"],
                    "status": status,
                    "headline": len(items) if status == "ok" else (0 if status == "empty" else None),
                    "unit": "题",
                    "sub": "已录错题总量（含 A 级）",
                    "lines": lines[:3],
                    "members": [it["id"] for it in items],
                    "total_count": len(items),
                    "onboard": "使用 kaoyan-math-review 录入第一道错题。",
                }
            )

        elif subj == "vocab":
            due_ids = [it["id"] for it in items if it["is_due"]]
            lv_cnt = Counter(it["status"] for it in items)
            f_tot = res["meta"].get("first_total", 0)
            f_prob = res["meta"].get("first_problem", 0)
            r_tot = res["meta"].get("repair_total", 0)
            lines = []
            if status == "ok":
                lines.append({"k": "到期词", "v": f"{len(due_ids)} 个", "members": due_ids})
                lines.append({"k": "掌握分布", "v": f"新词 {lv_cnt['新词']} / 模糊 {lv_cnt['模糊']} / 基本 {lv_cnt['基本掌握']} / 熟练 {lv_cnt['已熟练']}", "members": []})
                lines.append({"k": "首轮问题", "v": f"{f_prob}/{f_tot} 次（回炉另计 {r_tot} 次）" if f_tot else "暂无首轮日志", "members": []})
                if due_ids:
                    today_due.append({"id": "due-vocab", "subject": "vocab", "label": f"难词到期 {len(due_ids)} 个", "reason": "按辨认优先每轮 10 词过完首轮", "members": due_ids, "handoff": "今天的到期难词全部过一遍，每轮 10 个，首轮完成后再回炉。"})
                    radar.append({"subject": "vocab", "label": "难词到期", "count": len(due_ids), "unit": "词", "members": due_ids})
                by_et: dict[str, list[str]] = defaultdict(list)
                for it in items:
                    for et in it["error_types"]:
                        by_et[et].append(it["id"])
                weaknesses["vocab"] = {
                    "label": "英语难词",
                    "groups": [{"title": "易错类型分布", "note": f"按词卡统计（共 {len(items)} 词，标签可多选）", "bars": _bar_list(by_et, len(items), "词")}],
                }
                trends_subjects.append(
                    {
                        "subject": "vocab",
                        "label": "难词近 14 天首轮日志",
                        "note": "仅计 phase=first；回炉不计入首轮分母",
                        "unit": "次",
                        "series": _subject_daily_series([e for e in res["events"] if e["kind"] == "first"], as_of, 14),
                    }
                )
            cards.append(
                {
                    "subject": "vocab",
                    "label": meta["label"],
                    "short": meta["short"],
                    "status": status,
                    "headline": len(due_ids) if status == "ok" else (0 if status == "empty" else None),
                    "unit": "到期",
                    "sub": f"难词本共 {len(items)} 词" if status == "ok" else "",
                    "lines": lines[:3],
                    "members": due_ids,
                    "total_count": len(items),
                    "onboard": "使用 kaoyan-vocab 导入第一批难词。",
                }
            )

        elif subj == "reading":
            pending_ids = [it["id"] for it in items if it["needs_review"]]
            att_cnt = res["meta"].get("attempts_count", 0)
            pending_ev_cnt = res["meta"].get("pending_events_count", 0)
            scores = _sort_by_date(res["meta"].get("attempt_scores") or [])
            lines = []
            if status == "ok":
                lines.append({"k": "待重做", "v": f"{len(pending_ids)} 条明细 / {pending_ev_cnt} 个事件", "members": pending_ids})
                lines.append({"k": "作答尝试", "v": f"{att_cnt} 次（含全对）", "members": []})
                exams = Counter(it["exam_label"] for it in items)
                lines.append({"k": "卷别分布", "v": " / ".join(f"{k} {v}" for k, v in exams.most_common(3)) or "暂无错题", "members": []})
                if pending_ids:
                    today_suggested.append({"id": "sug-reading", "subject": "reading", "label": f"阅读/翻译待重做 {len(pending_ids)} 条", "reason": "未重做或重做仍错", "members": pending_ids, "handoff": "列出待重做的英语阅读/翻译错题，按卷别带我重做，先不剧透答案。"})
                    radar.append({"subject": "reading", "label": "阅读/翻译待重做", "count": len(pending_ids), "unit": "明细", "members": pending_ids})
                by_rc: dict[str, list[str]] = defaultdict(list)
                for it in items:
                    if it["root_cause"]:
                        by_rc[it["root_cause"]].append(it["id"])
                denom = sum(1 for it in items if it["root_cause"])
                weaknesses["reading"] = {
                    "label": "英语阅读与翻译",
                    "groups": [{"title": "错因构成", "note": f"已归因 {denom} 条明细（不称失分率）", "bars": _bar_list(by_rc, denom, "条")}],
                }
                trends_subjects.append(
                    {
                        "subject": "reading",
                        "label": "阅读/翻译近 14 天尝试",
                        "note": "仅计 attempts.csv 中的尝试记录",
                        "unit": "次",
                        "series": _subject_daily_series([e for e in res["events"] if e["kind"] == "attempt"], as_of, 14),
                        "scores": scores,
                    }
                )
            cards.append(
                {
                    "subject": "reading",
                    "label": meta["label"] + (f" · {'英语一' if cfg['exam_profile'].get('english') == 'en1' else '英语二'}" if cfg["exam_profile"].get("english") else ""),
                    "short": meta["short"],
                    "status": status,
                    "headline": len(pending_ids) if status == "ok" else (0 if status == "empty" else None),
                    "unit": "待重做",
                    "sub": f"累计尝试 {att_cnt} 次" if status == "ok" else "",
                    "lines": lines[:3],
                    "members": pending_ids,
                    "total_count": len(items),
                    "onboard": "使用 kaoyan-reading 录入第一篇阅读或翻译复盘。",
                }
            )

        elif subj == "writing":
            scored_items = [it for it in items if it["score"] is not None]
            latest_scored = _latest_by_date(scored_items)
            latest_item = _latest_by_date(items)
            has_exam_col = any(bool(it.get("exam")) for it in items)
            lines = []
            if status == "ok":
                part_cnt = Counter(it["part"] for it in items)
                lines.append({"k": "分段统计", "v": f"Part A {part_cnt['A']} 篇 / Part B {part_cnt['B']} 篇", "members": []})
                if latest_scored is not None:
                    lines.append({"k": "估分记录", "v": f"最近 {latest_scored['score']:g}（仅作单篇参考，不推满分）", "members": [latest_scored["id"]]})
                else:
                    lines.append({"k": "估分记录", "v": "暂无有效估分", "members": []})
                focus = latest_item["focus"] if latest_item else ""
                lines.append({"k": "最近重点", "v": focus or "未填", "members": [latest_item["id"]] if latest_item else []})
                by_iss: dict[str, list[str]] = defaultdict(list)
                for it in items:
                    for iss in it["issues"]:
                        by_iss[iss].append(it["id"])
                weaknesses["writing"] = {
                    "label": "英语写作",
                    "groups": [{"title": "问题类型频次", "note": f"基于 {len(items)} 篇记录（标签可多选）", "bars": _bar_list(by_iss, len(items), "篇")}],
                }
                trends_subjects.append(
                    {
                        "subject": "writing",
                        "label": "写作近 14 天产出",
                        "note": "按 records.csv 写作日期统计" if has_exam_col else "不区分英一/英二（records.csv 无卷别列）",
                        "unit": "篇",
                        "series": _subject_daily_series(res["events"], as_of, 14),
                    }
                )
            cards.append(
                {
                    "subject": "writing",
                    "label": meta["label"],
                    "short": meta["short"],
                    "status": status,
                    "headline": len(items) if status == "ok" else (0 if status == "empty" else None),
                    "unit": "篇",
                    "sub": "已记录习作（仅状态展示，不进周练）",
                    "lines": lines[:3],
                    "members": [it["id"] for it in items],
                    "total_count": len(items),
                    "onboard": "使用 kaoyan-writing 批改并记录第一篇习作。",
                }
            )

        elif subj == "politics":
            pending_ids = [it["id"] for it in items if it["needs_review"]]
            so_cnt = res["meta"].get("status_only_redo", 0)
            if res["meta"].get("summary_md"):
                reports_for_res.append({"subject": "politics", "label": "政治错题一句话教训总结 (summary.md)", "rel_path": "summary.md", "body": res["meta"]["summary_md"]})
            lines = []
            if status == "ok":
                lines.append({"k": "待重做", "v": f"{len(pending_ids)} 题", "members": pending_ids})
                kind_cnt = Counter(it["source_kind"] for it in items)
                lines.append({"k": "来源结构", "v": " / ".join(f"{k} {v}" for k, v in kind_cnt.most_common(3)), "members": []})
                lines.append({"k": "待补证据", "v": f"{so_cnt} 题（仅改状态未入总结）" if so_cnt else "全部证据齐全", "members": [it["id"] for it in items if "待补重做证据" in it["flags"]]})
                if pending_ids:
                    today_suggested.append({"id": "sug-politics", "subject": "politics", "label": f"政治待重做 {len(pending_ids)} 题", "reason": "未重做、仍错或蒙对/犹豫", "members": pending_ids, "handoff": "按科目挑出政治待重做题带我复盘，先不显示答案。"})
                    radar.append({"subject": "politics", "label": "政治待重做", "count": len(pending_ids), "unit": "题", "members": pending_ids})
                by_rc: dict[str, list[str]] = defaultdict(list)
                for it in items:
                    if it["root_cause"]:
                        by_rc[it["root_cause"]].append(it["id"])
                denom = sum(1 for it in items if it["root_cause"])
                weaknesses["politics"] = {
                    "label": "政治选择题",
                    "groups": [{"title": "根因构成", "note": f"已归因 {denom} 题", "bars": _bar_list(by_rc, denom, "题")}],
                }
                trends_subjects.append(
                    {
                        "subject": "politics",
                        "label": "政治近 14 天作答尝试",
                        "note": "来自 attempts.csv",
                        "unit": "次",
                        "series": _subject_daily_series(res["events"], as_of, 14),
                    }
                )
            cards.append(
                {
                    "subject": "politics",
                    "label": meta["label"],
                    "short": meta["short"],
                    "status": status,
                    "headline": len(pending_ids) if status == "ok" else (0 if status == "empty" else None),
                    "unit": "待重做",
                    "sub": f"累计题库 {len(items)} 题" if status == "ok" else "",
                    "lines": lines[:3],
                    "members": pending_ids,
                    "total_count": len(items),
                    "onboard": "使用 kaoyan-politics 录入第一批选择题错题。",
                }
            )

        elif subj == "major":
            due_ids = [it["id"] for it in items if it["is_due"]]
            new_ids = [it["id"] for it in items if it["status"] == "未开始"]
            prob_ids = [it["id"] for it in items if it["problem_count"] > 0]
            tp = res["meta"].get("today_plan")
            major_label = meta["label"]
            if cfg["exam_profile"].get("major_name"):
                school = cfg["exam_profile"].get("school") or ""
                major_label = f"{school + ' ' if school else ''}{cfg['exam_profile']['major_name']}".strip()
            lines = []
            if status == "ok":
                lines.append({"k": "今日到期", "v": f"{len(due_ids)} 题（不含新题）", "members": due_ids})
                lines.append({"k": "新题待学", "v": f"{len(new_ids)} 题", "members": new_ids})
                lines.append({"k": "有历史问题", "v": f"{len(prob_ids)} 题", "members": prob_ids})
                if tp and tp.get("tasks"):
                    for t in tp["tasks"]:
                        reason_txt = f"已排计划 {t['minutes']} 分钟"
                        if t.get("has_partial"):
                            reason_txt += " · 已记录半题（未完整题）"
                        today_plan.append(
                            {
                                "id": f"plan-major-{tp['plan_id']}-{t['qid']}",
                                "subject": "major",
                                "label": t["title"] + ("" if t["whole"] else "（分段）"),
                                "reason": reason_txt,
                                "done": t["done"],
                                "has_partial": bool(t.get("has_partial", False)),
                                "done_source": t.get("done_source", ""),
                                "members": [t["item_id"]] if t["item_id"] else [],
                                "handoff": f"按今日已保存计划抽查专业课「{t['title']}」（plan_id={tp['plan_id']}）。",
                            }
                        )
                elif due_ids:
                    today_due.append({"id": "due-major", "subject": "major", "label": f"专业课到期 {len(due_ids)} 题", "reason": "待复习且到期日 ≤ 基准日", "members": due_ids, "handoff": "按到期优先级安排今天的专业课背诵任务。"})
                if due_ids:
                    radar.append({"subject": "major", "label": "专业课到期", "count": len(due_ids), "unit": "题", "members": due_ids})
                by_chap: dict[str, list[str]] = defaultdict(list)
                for it in items:
                    if it["problem_count"] > 0:
                        by_chap[it["chapter"]].append(it["id"])
                weaknesses["major"] = {
                    "label": major_label,
                    "groups": [{"title": "历史问题题章节分布", "note": f"共 {len(prob_ids)} 题出现过模糊/有问题/忘记", "bars": _bar_list(by_chap, len(prob_ids), "题")}],
                }
                trends_subjects.append(
                    {
                        "subject": "major",
                        "label": "专业课近 14 天背诵事件",
                        "note": "已排除 supersedes 覆盖事件",
                        "unit": "次",
                        "series": _subject_daily_series(res["events"], as_of, 14),
                    }
                )
            cards.append(
                {
                    "subject": "major",
                    "label": major_label,
                    "short": meta["short"],
                    "status": status,
                    "headline": len(due_ids) if status == "ok" else (0 if status == "empty" else None),
                    "unit": "到期",
                    "sub": f"已录 {len(items)} 题 · 新题 {len(new_ids)} 题" if status == "ok" else "",
                    "lines": lines[:3],
                    "members": due_ids,
                    "total_count": len(items),
                    "onboard": "使用 kaoyan-major-recite 录入第一批背诵题。",
                }
            )

    warnings.extend(weekly.get("warnings", []))
    all_events.extend(weekly.get("events", []))
    activity = _build_activity(all_events, as_of, enabled)

    # Countdown only when user explicitly configured exam_profile.exam_date.
    exam_date = cfg["exam_profile"].get("exam_date")
    days_left = None
    if exam_date:
        try:
            days_left = (date.fromisoformat(exam_date) - as_of).days
        except ValueError:
            days_left = None

    return {
        "view_schema": "kaoyan-dashboard-v1",
        "workspace_name": cfg["workspace_name"],
        "profile_origin": cfg["profile_origin"],
        "timezone": cfg["timezone"],
        "as_of": cfg["as_of_str"],
        "built_at": cfg["built_at"],
        "exam_profile": cfg["exam_profile"],
        "days_left": days_left,
        "enabled_subjects": enabled,
        "subject_meta": {s: SUBJECT_META[s] for s in enabled},
        "subject_status": subject_status,
        "today": {
            "plan": today_plan,
            "due": today_due,
            "suggested": today_suggested,
            "radar": radar,
        },
        "cards": cards,
        "tables": tables,
        "trends": {
            "activity": activity,
            "subjects": trends_subjects,
        },
        "weaknesses": weaknesses,
        "weekly": {
            "status": weekly["status"],
            "cooldown_days": cfg["cooldown_days"],
            "filter_current_exam": cfg["filter_current_exam"],
            "sheets": weekly["sheets"],
            "cooldown": weekly["cooldown"],
        },
        "resources": {
            "configured": cfg["dashboard"]["resources"],
            "reports": reports_for_res,
            "commands": [
                {"subject": s, "label": SUBJECT_META[s]["label"], "cmd": f"调用 {SUBJECT_META[s]['skill']} 帮我复盘今天的内容"}
                for s in enabled
            ] + [{"subject": "weekly", "label": "跨科周复盘", "cmd": "python -B skills/kaoyan-weekly-review/scripts/weekly_review.py plan"}],
        },
        "saved_views": cfg["dashboard"]["views"],
        "integrations": cfg["integrations"],
        "quality_warnings": warnings,
    }
