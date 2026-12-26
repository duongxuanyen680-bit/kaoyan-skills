# Contributing to `kaoyan-skills`

欢迎提交新的通用技能、考种预设包、漏洞修复或文档改进。

## 三层架构与贡献位置

- **`skills/<name>/`**：通用核心逻辑、数据契约和独立 Python 脚本。不要在 `skills/` 内写死特定年份、单卷种或私人路径，也不要从仓库根目录导入 Python 模块（确保单个技能目录可独立复制使用）。
- **`presets/<subject>/<preset-id>/`**：可选的考种、年份或院校预设包。遵守 [presets/README.md](presets/README.md) 中的版权边界，不提交完整真题 PDF、扫描件、教辅解析或个人做题记录。
- **`profiles/`**：统一跨科配置模板（`profile.json` 结构）。

## 编码与文件规范

- 所有文本文件必须使用 **BOM-free UTF-8**。
- 所有脚本仅使用 Python 标准库（可选外部渲染/检查工具必须明确降级路径）。
- 运行 Python 请带 `-B`，不要提交 `__pycache__/`、`*.pyc`、`*.bak` 或任何个人学习数据。
- 新增技能时，`skills/<name>/SKILL.md` 必须包含合法 YAML frontmatter（`name` 与目录名一致，`description` 非空且清楚说明触发条件与与相近技能的分工）。

## 本地校验

提交前请运行：

```bash
python -B scripts/verify_repo.py --scope all
```

如需在本地追加个人隐私正则检查（不提交到仓库），可在仓库根目录创建被 `.gitignore` 忽略的 `.verify-local-patterns.txt`，每行一个正则。

## 多 Agent 并行协同规范

- 每个并行 Agent 或独立任务使用独立 `git worktree` 与专属分支，禁止共享同一工作目录或并发改动同一个 `skills/<name>/` 目录。
- 并行任务将决策记录写入 `.audit/<task-slug>.tsv`（固定 6 列 `ts\tphase\tdecision\twhy\tevidence\tresult`，禁止 `=`/`+`/`-`/`@` 开头），不要并发写入根目录 `decisions.tsv`、`PROGRESS.md` 或 `TASK_POOL.md`；仅在汇总合并前运行 `python -B scripts/merge_audit.py --merge` 并更新总表。
- 修改共享块时只改唯一权威源 `scripts/shared_plumbing.py`，再执行 `python -B scripts/sync_shared.py --write` 同步至技能脚本。
- 提交 PR 前确认 `python -B scripts/merge_audit.py --check`、`python -B scripts/sync_shared.py --check` 与 `KAOYAN_REQUIRE_NODE_CHECK=1 python -B scripts/verify_repo.py --scope all` 全部通过。
