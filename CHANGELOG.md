# Changelog

## Unreleased

### Added
- 拆分为 `skills/` + `presets/` + `profiles/` 三层结构，新增 [presets/README.md](presets/README.md) 与常见考种配置模板（`profile.example.json`、`math1-en1-408.json`、`math3-en2-econ.json`、`humanities-en1-no-math.json`）。
- 新增独立离线学习库技能 [kaoyan-dashboard](skills/kaoyan-dashboard/SKILL.md)（「考研工作台 · 学习库」）及根目录转发入口 `scripts/dashboard.py`：零 CDN 单文件 HTML 输出，内置离线 **KaTeX 0.19.0**（20 个 WOFF2 字体 base64 内联），提供今日/学习库/趋势/薄弱点/资料五视图、多条件筛选抽屉、深浅色切换与 64 种科目启用子集只读安全护栏；`init_workspace.py` 新增 `--with-dashboard`、`--exam-date`、`--timezone` 与 `--target-year` 选项。
- 统一 `profile.json` 与活动配置指针机制（`KAOYAN_PROFILE` -> `./profile.json` -> `KAOYAN_PROFILE_POINTER` / `~/.config/kaoyan-skills/active-profile.json`），支持 `init_workspace.py --set-default` 及重跑保留自定义配额与路径。
- 新增跨技能共享源码 `scripts/shared_plumbing.py`、同步防漂移工具 `scripts/sync_shared.py`（接入 `verify_repo.py --scope static`）及仓库工具单元测试 `scripts/test_repo_tools.py`，保持各技能独立拷贝零外部导入的同时消除代码漂移。
- 新增技能交接边表 `skills/edges.json`：登记每条交接的触发条件与要带的字段，以及每条只读关系读哪些文件，并由 `verify_repo.py --scope static` 与各技能文档核对。补齐拍照转写、周练写回、看板、各科复盘与命题技能之间缺失的交接说明。
- `profile.json` 的 `defaults` 新增 `review_intervals`（默认 `[1, 3, 7, 14, 30]`），供后续阅读、写作和政治的到期日使用，目前还没有技能读取。重跑 `init_workspace.py` 会给旧配置补上，已有的自定义值不变。
- `kaoyan-hv-analysis/scripts/md_to_pdf.py` 新增 `--offline` 零 CDN 纯离线 HTML 导出模式，并支持 `BROWSER_PATH` 与 `CHROME_PATH` 环境变量。
- 为全部有状态技能补齐「无终端纯对话模式」降级规范，明确跳过脚本执行、禁止宣称已写入本地文件并在回复末尾输出可复制待导入记录。
- 新增六场景端到端回归测试 `scripts/test_e2e_scenarios.py`、跨平台 CI 矩阵（Ubuntu + Windows Python 3.10/3.11/3.13 + macOS Python 3.11 + Node.js 模板 JS 语法门禁）、`CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`.gitattributes` 与 Issue/PR 模板。

### Fixed
- 修复 `kaoyan-vocab` 同一个词换会话重复升级、未到期做对也升级的问题：首轮做对只有在已到期且当天第一次记首轮时才升级并后移到期日，其余情况只记日志和次数，并在单词评分的输出里说明原因；做错或犹豫仍随时生效。`vocab.csv` 与 `review_log.csv` 表头不变。
- 修复 `kaoyan-major-recite` 没到期就复习也升级的问题：提前自评熟练只记完成次数，级别和下次日期不变；模糊、有问题、忘记仍随时生效。`kaoyan-dashboard` 的专业课到期日同步改用这条规则。级别按事件记录重算，所以升级后，以前提前复习过的题可能降级、提前到期；历史记录不会丢。
- 修复 Issue #3–#14 涉及的跨技能完整性、并发、重放、作用域与时区问题：
  - `kaoyan-math-review`：支持数一/数三概率统计模块、`{卷种}` 动态归纳标题、`真题估分.csv` 按 `(年份, 卷种)` 双卷共存、`--manifest` 原子幂等写入 `正文/错题/` 与独立纯题干 `正文/题干/`；新增 `.store.lock` 文件锁、哈希防撞命名、旧清单重放与手工编辑冲突拦截、`--export-live` 与 `remove_deep_dive` 修正支持。
  - `kaoyan-reading`：引入 `exam`（`en1`/`en2`/`待确认`）隔离英语一/二同题号记录，同键重放保留既有重做状态，强制五字段关联校验与旧表自动备份迁移；补全 `new-question.md` 全部 6 种新题型及英语二示例。
  - `kaoyan-vocab`：修复 `--count 0` 全量到期选词与省略 `--count` 读配置默认值的区分、`upsert --dry-run` 零落盘与双表原子写入/`.grade-pending` 崩溃恢复。
  - `kaoyan-writing`：区分英一/英二字数范围并补齐英二 Part B（15 分）五档评分标准；落盘前校验并规范化 `X/Y` 分数，历史坏行跳过统计并打印行号警告；补充 `records.py` 可选 `--exam en1|en2` 口径说明。
  - `kaoyan-major-recite`：新增 8 元结构化题源锚点、`expected_version` 跨版本保护、`extra: true` 计划外加练与缺失目录只读查询安全返回空状态。
  - `kaoyan-politics`：准确规范 `<politics_dir>/data/` 存储布局与全部子命令文档，支持自定义习题集书名与模拟卷归档防覆盖。
  - `kaoyan-weekly-review`：改为独立纯题干白名单抽取并强化防剧透校验（拦截 `答案：B`、`#### 完整推导` 等泄露，不误杀“求函数的解析式”/“空间解析几何”/“解答题”），分离卷种冷却键与 `filter_current_exam` 开关，改为排他 `"x"` 创建 `-HHMMSS-NN` 递增命名并自动清理失败半成品。
  - 统一配置与时区校验：所有脚本对显式传入的无效 `KAOYAN_PROFILE` / `--config`（含误传活动指针文件、空对象或缺失科目路径）立即报错停止，绝不回退技能默认目录；Windows 无 `tzdata` 时安全解析 `profile.json` 时区并回退固定偏移；`init_workspace.py` 切卷仅刷新自动绑定预设并按 `数学二 ↔ 数学一/三` 切换默认配额，增开科目同步 `weekly_review.enabled_modules` 同时保留自定义配置。
- 修复 `math-examiner/scripts/summarize_csv.py` 在数一/数三未配置 `presets.math_index` 时回退到数二题库的问题（现以退出码 `2` 拒绝并输出 `source_csv`/`source_origin`）。
- 清理 `verify_repo.py` 硬编码个人路径并升级为通用隐私正则 + `.verify-local-patterns.txt` + 动态技能发现 + 共享代码防漂移校验 + 看板 JS 语法检查。
- 全面清理技能文档与预设包中的商业讲义、Notion 与私有工作区残留：移除翻译商业讲师及讲次体系并改为通用翻译技法类别，替换 Notion 术语与第三方外部聚合站链接，统一命令示例为 `python -B`，精简 `kaoyan-hv-analysis/SKILL.md` 提示词体积，并修正预设元数据（数二 CSV 实际 SHA256、827 回忆稿 354 行与 2025 选择题 58 分缺第 30 题说明、政治 2027 手册考前热点占位时效声明与准确字数、英语预设统一头部元信息与路径修正）。
- 升级 `.github/workflows/verify.yml` 至 `actions/checkout@v6`、`actions/setup-python@v6` 与 `actions/setup-node@v4`，扩展至三操作系统多版本 Python 矩阵并强制执行看板 JS 语法检查。
