# Changelog

## Unreleased

### Added
- 拆分为 `skills/` + `presets/` + `profiles/` 三层结构，新增 [presets/README.md](presets/README.md) 与常见考种配置模板（`profile.example.json`、`math1-en1-408.json`、`math3-en2-econ.json`、`humanities-en1-no-math.json`）。
- 统一 `profile.json` 与活动配置指针机制（`KAOYAN_PROFILE` -> `./profile.json` -> `KAOYAN_PROFILE_POINTER` / `~/.config/kaoyan-skills/active-profile.json`），支持 `init_workspace.py --set-default` 及重跑保留自定义配额与路径。
- `kaoyan-hv-analysis/scripts/md_to_pdf.py` 新增 `--offline` 零 CDN 纯离线 HTML 导出模式。
- 新增四场景端到端回归测试 `scripts/test_e2e_scenarios.py`、GitHub Actions CI（Ubuntu + Windows，Python 3.11）、`CONTRIBUTING.md`。

### Fixed
- 修复 `kaoyan-reading` 英语一/二同卷同题号覆盖错题的问题：引入 `exam`（`en1`/`en2`/`待确认`）维度、支持旧表迁移与 `--exam` 重做更新；补全 `new-question.md` 全部 6 种新题型及英语二 `多项对应`/`小标题对应` 示例。
- 修复 `kaoyan-major-recite` 跨年同名题锚点冲突及空目录只读检查崩溃：新增结构化题源字段并拒绝无显式修订标记的冲突覆盖。
- 修复 `kaoyan-math-review` 拦截数一/数三概率统计模块、硬编码“数学二”归纳标题、`真题估分.csv` 同年跨卷覆盖及 `--manifest` 未落盘 `正文/错题/` 与 `正文/题干/` 的断点。
- 修复 `kaoyan-weekly-review` 提前泄露 `#### 完整推导` 等解析内容的安全漏洞：改为独立纯题干白名单抽取、扩大防剧透校验、支持数一/数三概率模块独立配额及 `exam` 冷却键隔离。
- 清理 `verify_repo.py` 硬编码个人路径及预设说明中的本地草稿/公众号/外部工具残留，改为通用隐私正则 + 可选 `.verify-local-patterns.txt` 与动态技能发现。
