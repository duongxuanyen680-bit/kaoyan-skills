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
- 在 `SKILL.md` 或 `references/` 里点名另一个技能时，要在 [skills/edges.json](skills/edges.json) 登记这两个技能之间的边。`handoff` 是交接，写明触发条件 `when` 和要带的字段 `carries`，两端文档都要点名对方并写出每个字段。`reads` 是只读对方的数据，在 `files` 里列出文件。每个技能至少有一条边，`verify_repo.py --scope static` 会逐条核对。

## 本地校验

提交前请运行：

```bash
python -B scripts/verify_repo.py --scope all
```

如需在本地追加个人隐私正则检查（不提交到仓库），可在仓库根目录创建被 `.gitignore` 忽略的 `.verify-local-patterns.txt`，每行一个正则。

修改跨技能共享块时只改唯一权威源 `scripts/shared_plumbing.py`，再执行 `python -B scripts/sync_shared.py --write` 同步至技能脚本，并在提交前确认 `python -B scripts/sync_shared.py --check` 与 `KAOYAN_REQUIRE_NODE_CHECK=1 python -B scripts/verify_repo.py --scope all` 全部通过。
