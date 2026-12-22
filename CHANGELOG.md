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
- 修复 `math-examiner/scripts/summarize_csv.py` 在数一/数三未配置 `presets.math_index` 时回退到数二题库的问题（现以退出码 `2` 拒绝并输出 `source_csv`/`source_origin`）；`init_workspace.py` 切卷时仅刷新自动绑定预设并保留自定义路径（附 `[WARN]` 提醒）。
- 修复 `init_workspace.py` 在已有工作区新增科目时未同步 `weekly_review.enabled_modules` 的问题，同时保留手动停用科目与自定义配额；`weekly_review.py` 支持显式空列表 `enabled_modules: []`。
- 修复 `kaoyan-weekly-review` 防剧透正则漏检 `答案：B` / 误杀 `求函数的解析式`、`空间解析几何` 与 `解答题` 的问题，新增行内注释锚点与严格 `selected_ids` / 同名题逐块顺序校验。
- 修复 `kaoyan-weekly-review` 同日同秒连续出卷覆盖上一套文件与冷却记录的问题，改为排他 `"x"` 创建并支持 `-HHMMSS-NN` 递增后缀与失败清理。
- 升级 `.github/workflows/verify.yml` 至 `actions/checkout@v6` 与 `actions/setup-python@v6`（原生 Node.js 24），消除双平台 Node.js 20 弃用警告。
