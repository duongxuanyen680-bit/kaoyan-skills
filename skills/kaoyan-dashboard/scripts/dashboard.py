#!/usr/bin/env python3
"""Standalone CLI for kaoyan-dashboard (strictly read-only over study stores).

Usage:
  python -B scripts/dashboard.py inspect [--config <profile.json>] [--now YYYY-MM-DD] [--format json|text]
  python -B scripts/dashboard.py build   [--config <profile.json>] [--output <path>] [--if-stale] [--now YYYY-MM-DD]
  python -B scripts/dashboard.py self-test
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from dashboard_core.builder import BuildError, build_dashboard, collect_data
from dashboard_core.config import ConfigError, resolve_config


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="Build or inspect the pure-local Kaoyan dashboard & study library")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="只读检查当前工作区数据源与记录统计")
    p_ins.add_argument("--config", help="profile.json 路径（缺省读取活动配置指针）")
    p_ins.add_argument("--now", help="基准日期 YYYY-MM-DD")
    p_ins.add_argument("--format", choices=["text", "json"], default="text")

    p_bld = sub.add_parser("build", help="生成离线单文件 HTML 考研工作台与本地学习库")
    p_bld.add_argument("--config", help="profile.json 路径（缺省读取活动配置指针）")
    p_bld.add_argument("--output", help="输出 HTML 路径（缺省读 dashboard.output 或 ./views/dashboard.html）")
    p_bld.add_argument("--if-stale", action="store_true", help="仅在源数据或基准日变更时重建")
    p_bld.add_argument("--now", help="基准日期 YYYY-MM-DD")

    sub.add_parser("self-test", help="在隔离临时目录运行看板回归测试")
    args = ap.parse_args()

    if args.cmd == "self-test":
        import test_dashboard

        return int(test_dashboard.main())

    try:
        cfg = resolve_config(
            config_path=args.config,
            output_override=getattr(args, "output", None),
            now_arg=args.now,
        )
        if args.cmd == "inspect":
            model, input_hash = collect_data(cfg)
            summary = {
                "workspace": model["workspace_name"],
                "as_of": model["as_of"],
                "enabled_subjects": model["enabled_subjects"],
                "subject_status": model["subject_status"],
                "counts": {s: len(rows) for s, rows in model["tables"].items()},
                "weekly_sheets": len(model["weekly"]["sheets"]),
                "quality_warnings": model["quality_warnings"],
                "input_hash": input_hash,
            }
            if args.format == "json":
                print(json.dumps(summary, ensure_ascii=False, indent=2))
            else:
                print(f"工作区：{summary['workspace']} | 基准日：{summary['as_of']} | 哈希：{input_hash[:12]}")
                for s in summary["enabled_subjects"]:
                    print(f"  - {s:10s} | {summary['subject_status'][s]:11s} | {summary['counts'][s]} 条")
                print(f"  - weekly     | {model['weekly']['status']:11s} | {summary['weekly_sheets']} 份")
                for w in summary["quality_warnings"]:
                    print(f"  [WARN] {w}")
            return 0

        if args.cmd == "build":
            status, model = build_dashboard(cfg, if_stale=args.if_stale)
            print(
                f"{status}: output={cfg['dashboard']['output']} "
                f"subjects={len(model['enabled_subjects'])} "
                f"warnings={len(model['quality_warnings'])} "
                f"hash={model['input_hash'][:12]}"
            )
            return 0
    except (ConfigError, BuildError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
