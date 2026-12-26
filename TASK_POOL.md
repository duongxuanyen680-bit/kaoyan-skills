# TASK_POOL · kaoyan-skills

| ID | 优先级 | 波次 | 任务 | 依赖 | 状态 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| A0 | P0 | A0 | 初始化 `GOAL.md`、`PROGRESS.md`、`ARCHITECTURE_DECISIONS.md`、`TASK_POOL.md`、`decisions.tsv` | - | done | `7663345` |
| A1 | P0 | A1 | 修复 `init_workspace.py` 写作 `records.csv` 11 列表头漂移；`md_to_pdf.py` 加 `reconfigure` 守卫；删除死代码 `_extract_anchor_bodies` 与未使用 `stdin_text` | A0 | done | `17dfdba` |
| A2 | P0 | A2 | 在 `scripts/shared_plumbing.py` 统一 `profile_discovery`（含 `utf-8-sig` 指针读取）并迁移 10 处调用方 | A1 | done | `SHARED_SYNC_OK` + `verify_repo --scope all` PASS |
| A3 | P0 | A3 | 统一 `exam_aliases`、`math_body_naming`、`weekly_spoiler_validation`，修复 `adapters.py` 与 `weekly_review.py` 漂移缺陷 | A2 | in_progress | 保留 `adapters.py` 写作 `<=30` 与 `-6` 契约 |
| A4 | P1 | A4 | 拆分 `weekly_review.py` 的 `run_self_test()` 到 `test_weekly_review.py` 并加固周练加载器 | A3 | pending | 保留 `weekly_review.py self-test` CLI |
| A5 | P1 | A5 | 清理 `kaoyan-dashboard/assets/template.html` 重复常量、硬编码 `COLOR_MAP`、冗余 `appendChild` | A3 | pending | 保持单文件离线架构 |
| A6 | P0 | A6 | 强化 `sync_shared.py` 未标记重复守卫、`verify_repo.py` 结构校验与 AST 独立性门禁、新增 `scripts/test_contracts.py` | A4, A5 | pending | 机器可执行防回归约束 |

## 待确认 / 暂缓事项

| 项 | 原因 | 当前处理 |
| --- | --- | --- |
| 各技能 CLI 错误退出码统一（`1` vs `2`） | 可能影响已有外部调用方或用户脚本预期，属对外契约变更 | 保持现有退出码，记录待确认 |
| 为各学科 CLI 增加 `--config` 参数 | 当前只有 `weekly_review.py` 和 `dashboard.py` 支持，学科脚本统一走 `KAOYAN_PROFILE`；非降熵必需 | 暂缓，避免扩大 CLI 表面积 |
| `kaoyan-politics/scripts/politics.py` 内部拆分为多文件 | 虽体量较大（1914 行），但作为单技能独立拷贝脚本，多文件会增加跨文件同步与维护面 | 暂缓，优先完成高收益跨技能归一 |
| `local_store.py:342` `__getattr__` 兼容垫片 (`DEFAULT_STORE`/`DEFAULT_STORE_DIR`) | 仓库内无调用方，但可能有仓库外历史脚本引用 | 标记待确认，不在本轮删除 |
| `adapters.py:_summarize_major_question` 历史窗口 (`-6` vs `-5`) 与 `review.py:summarize` | 需核对 `test_dashboard.py` 及看板展示契约是否依赖 6 条 | 在 A3 核查后决定保留或记录 ADR |
