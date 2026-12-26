# PROGRESS · kaoyan-skills 架构降熵进度

## 当前状态

- **分支**：`architecture_entropy_reduction`
- **基线提交**：`7acc854`
- **当前阶段**：Wave A0–A6 全部收敛完成（已通过 `KAOYAN_REQUIRE_NODE_CHECK=1` 全量校验与跨技能契约测试）
- **基线验证**：`python -B scripts/verify_repo.py --scope all` 已通过（15 个技能静态门禁、AST 独立性隔离、未标记重复守卫、`profiles/*.json` 全量校验、模板契约、跨技能契约测试、全部单测与 6 场景端到端测试均绿，Node 环境可用）。

## 波次总览

- [x] 基线盘点与只读架构审计（识别共享 plumbing 漂移、周练与看板校验偏差、`records.csv` 表头漂移、死代码、门禁缺口）
- [x] Wave A0：初始化 `GOAL.md`、`PROGRESS.md`、`ARCHITECTURE_DECISIONS.md`、`TASK_POOL.md`、`decisions.tsv`（`7663345`）
- [x] Wave A1：修复 `init_workspace.py` `records.csv` 11 列表头漂移、`md_to_pdf.py` `reconfigure` 守卫、删除死代码 `_extract_anchor_bodies` 与未使用 `stdin_text`（`17dfdba`）
- [x] Wave A2：将 active profile 发现与 BOM 安全指针读取统一收口至 `scripts/shared_plumbing.py`（`bd86300`）
- [x] Wave A3：统一反剧透、数学正文命名、考种/模块别名与周练校验逻辑，修复 `adapters.py` 一致性缺陷（`3fd1466`）
- [x] Wave A4：拆分 `weekly_review.py` 的 `run_self_test()` 到 `test_weekly_review.py` 并加固周练加载器（`e29590f`）
- [x] Wave A5：清理 `kaoyan-dashboard/assets/template.html` 重复常量与冗余 DOM append（`563d668`）
- [x] Wave A6：强化可执行架构门禁（未标记重复守卫、`profiles/*.json` 结构校验、AST 独立性隔离、模板占位校验）与跨技能契约测试 `scripts/test_contracts.py`（顺带捕获并修复 `adapters.py:682` 遗留 `_hashed_body_name` 潜在 `NameError`）

## 恢复指令

中断恢复时：
1. 查看 `git status`、`git log -n 10 --oneline` 与本文件、[`TASK_POOL.md`](TASK_POOL.md)、[`decisions.tsv`](decisions.tsv)。
2. 运行 `python -B scripts/sync_shared.py --check` 与 `python -B scripts/verify_repo.py --scope all` 确认当前树状态。
3. 从 `TASK_POOL.md` 中下一个未完成且无阻塞依赖的波次继续执行。
