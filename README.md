<div align="center">

# kaoyan-skills

面向考研全科的 15 个本地优先 AI Agent 技能。

覆盖数学一/二/三、英语一/二、政治和任意专业课。所有脚本只用 Python 3.10+ 标准库，数据保存在你自己的本地目录。

[![Verify](https://github.com/duongxuanyen680-bit/kaoyan-skills/actions/workflows/verify.yml/badge.svg)](https://github.com/duongxuanyen680-bit/kaoyan-skills/actions/workflows/verify.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Skills](https://img.shields.io/badge/Skills-15-2ea44f.svg)](#15-个技能一览)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20Stdlib-3776ab.svg)](#依赖说明)
[![Storage](https://img.shields.io/badge/Storage-Local%20MD%2FCSV%2FJSON-orange.svg)](#仓库目录)

</div>

把 `skills/` 下的任意目录复制到 Codex、Antigravity、Claude Code、Cursor 或 Gemini CLI 就能使用。你只装其中一两个技能也能单独跑。如果不方便开终端，也可以只把对应的 `SKILL.md` 和 `references/` 传进纯对话窗口。

---

## 目录

- [工作原理](#工作原理)
- [和直接问聊天 AI 的区别](#和直接问聊天-ai-的区别)
- [快速开始](#快速开始)
- [纯对话用法（无终端）](#纯对话用法无终端)
- [离线考研工作台与本地学习库](#离线考研工作台与本地学习库)
- [15 个技能一览](#15-个技能一览)
- [不同卷种怎么用](#不同卷种怎么用)
- [对话示例](#对话示例)
- [仓库目录](#仓库目录)
- [依赖说明](#依赖说明)
- [常见问题](#常见问题)
- [贡献与许可](#贡献与许可)

---

## 工作原理

<p align="center">
  <img src="assets/architecture.svg" alt="kaoyan-skills 架构图" width="900">
</p>

仓库拆成三层，对应图里的不同位置：

- `skills/`：15 个独立技能，分为学科复盘（6 个）、命题研究（5 个）和学习工具（4 个）。每个技能自带操作规范与 Python 标准库脚本，不写死特定卷种或私人路径。
- `presets/`：可选的卷种、年份和院校预设包（数学二、英语一、英语二差异说明、英语一写作模板、政治分析题模板手册、上海交大 827 示范索引）。缺失预设时技能会自动降级为直接分析你给出的题目。
- `profiles/`：统一配置文件 `profile.json` 及其考种模板。一次初始化后，所有有状态技能自动定位你的本地数据目录、时区、启用科目和周练配额。

---

## 和直接问聊天 AI 的区别

在普通聊天窗口里粘提示词，关掉会话就会丢掉记录，AI 也常把蒙对的题或看懂的解析算成已经掌握。`kaoyan-skills` 把容易出错的环节交给了本地脚本：

| 环节 | 直接问聊天 AI | 使用 kaoyan-skills |
| --- | --- | --- |
| 错题与排程 | 无法跨会话追踪二刷与复发 | 写入本地 CSV/JSON 台账，支持排他文件锁、旧清单冲突拦截、重放保护、答案改动后重排与可配置冷却期 |
| 跨卷防覆盖 | 同一年英语一/二或跨年 408 容易相互覆盖 | 英语按 `exam` 隔离，数学估分按 `(年份, 卷种)` 共存，专业课用 8 元结构化锚点并拒绝静默覆盖 |
| 周练防剧透 | 练习题面容易夹带解析或答案 | 只从独立纯题干白名单取题面，校验 `答案：B`、`#### 完整推导` 等泄露并核对题号、锚点与逐题正文 |
| 配置与切换 | 每次新会话都要重新说明路径和考种 | 活动 `profile.json` 指针自动发现路径与时区；显式 `KAOYAN_PROFILE`/`--config` 无效即停，不静默串库 |
| 本地可视化与检索 | 只能在聊天记录里翻找，或被迫依赖 Notion | `kaoyan-dashboard` 生成零 CDN 单文件离线网页，内置 KaTeX 0.19.0、多表筛选、详情抽屉与一键交接指令 |
| 环境要求 | 常绑定某款笔记软件或付费接口 | 核心脚本只依赖 Python 3.10+ 标准库，离线可用 |

---

## 快速开始

### 1. 克隆仓库并安装技能

```bash
git clone https://github.com/duongxuanyen680-bit/kaoyan-skills.git
```

按你使用的客户端，将 `skills/` 下全部或需要的技能目录复制到对应路径：

| 客户端 | 技能目录 |
| --- | --- |
| 通用工作区标准 | `<your-workspace>/.agents/skills/` |
| Codex | `~/.codex/skills/` 或 `<your-workspace>/.codex/skills/` |
| Antigravity / Gemini | `~/.gemini/config/skills/`、`~/.gemini/antigravity/skills/` 或 `<your-workspace>/.agents/skills/` |
| Claude Code | `~/.claude/skills/` 或 `<your-workspace>/.claude/skills/` |
| Cursor | `<your-workspace>/.cursor/skills/` |

如果你只需要批改作文和背难词，只复制 `kaoyan-writing` 和 `kaoyan-vocab` 就能工作，不需要拷其他技能或 `presets/`。

### 2. 初始化个人数据目录

请把个人错题本、词库和 `profile.json` 放在克隆仓库的**外部**。这样以后运行 `git pull` 更新技能时，不会覆盖你的学习记录。

```bash
# 数一 + 英一 + 408 统考（统考不需要填院校名，可选 --with-dashboard 开启离线学习库）
python -B kaoyan-skills/scripts/init_workspace.py --dir ./my-kaoyan-data \
  --subjects math,vocab,reading,writing,politics,major \
  --math-exam 数学一 --english-exam en1 --major-name 408 --with-dashboard --set-default

# 生成本地离线单文件网页版「考研工作台 · 学习库」（零 CDN，内置离线 KaTeX）
python -B kaoyan-skills/scripts/dashboard.py build --config ./my-kaoyan-data/profile.json --if-stale

# 数三 + 英二 + 经济学
python -B kaoyan-skills/scripts/init_workspace.py --dir ./my-kaoyan-data \
  --subjects math,vocab,reading,writing,politics,major \
  --math-exam 数学三 --english-exam en2 --major-name 经济学 --set-default

# 不考数学的文科组合
python -B kaoyan-skills/scripts/init_workspace.py --dir ./my-kaoyan-data \
  --subjects vocab,reading,writing,politics,major \
  --english-exam en1 --major-name 文史综合 --set-default
```

加上 `--set-default` 后，脚本会把该 `profile.json` 写入活动配置指针，后续新会话不用再逐科设置环境变量。

对已有目录再次运行 `init_workspace.py` 时，它会保留你修改过的配额、路径和手动停用的科目，同时把新增加的非写作科目同步进 `weekly_review.enabled_modules`。显式切换 `--math-exam` 等参数时，只刷新仓库自动绑定的预设，并按 `数学二 ↔ 数学一/三` 切换默认数学配额（手动自定义配额保留）；`--target-year`、`--exam-date`（用于看板倒计时）和 `--timezone` 仅在显式传入时更新；附加 `--with-dashboard` 会补齐默认 `dashboard` 与禁用态 `integrations` 配置段。

现成的配置模板放在 [profiles/](profiles/)。

### 3. 路径发现顺序与环境变量

所有有状态技能按以下顺序定位数据目录：

1. 命令行参数（如 `--store-dir`、`--config`）
2. 对应科目的环境变量
3. 活动 `profile.json`（依次查找 `KAOYAN_PROFILE`、`./profile.json` 和指针文件 `~/.config/kaoyan-skills/active-profile.json`；显式指定 `KAOYAN_PROFILE` 或 `--config` 但文件缺失或无效时立即报错停止，绝不回退默认库）
4. 技能目录自身的 `data/`

常用环境变量如下：

| 环境变量 | 用途 |
| --- | --- |
| `KAOYAN_PROFILE` | 临时指定另一份 `profile.json` |
| `KAOYAN_PROFILE_POINTER` | 覆盖活动配置指针文件路径 |
| `KAOYAN_MATH_DATA_DIR` / `KAOYAN_VOCAB_DATA_DIR` / `KAOYAN_READING_DATA_DIR` | 覆盖数学、词汇、阅读目录 |
| `KAOYAN_WRITING_DATA_DIR` / `KAOYAN_POLITICS_DATA_DIR` / `KAOYAN_MAJOR_DATA_DIR` | 覆盖写作（兼容 `WRITING_DATA_DIR`）、政治、专业课目录 |
| `KAOYAN_MATH_INDEX_CSV` | 覆盖 `math-examiner/scripts/summarize_csv.py` 的默认索引 CSV |
| `KAOYAN_POLITICS_ESSAY_HANDBOOK` | 覆盖 `kaoyan-politics-essay` 的模板手册路径 |
| `CHROME_PATH` / `BROWSER_PATH` | 指定 Chrome、Edge 或 Chromium 路径，供 `md_to_pdf.py` 导出 PDF |

### 4. 运行自检

```bash
python -B scripts/verify_repo.py --scope all
```

脚本会检查目录清洁度、BOM-free UTF-8 编码、通用隐私路径、YAML frontmatter、Markdown 相对链接，并执行 7 套单元测试（含 `kaoyan-dashboard` 的 64 种科目启用子集只读与离线校验）、冒烟检查与 **6 场景端到端回归测试**（覆盖 `数一+英一+408`、`数三+英二+经济学`、`无数学文科组合`、`仅安装写作与词汇`、跨卷索引与增开科目回归，以及 Issue #3/#4 并发防覆盖、跨库隔离、配额切换与评分校验回归）。

---

## 纯对话用法（无终端）

没有本地 Python 或只用网页版对话 AI 时，按下面三步使用：

1. 上传目标技能的 `SKILL.md` 和相关 `references/` 文档。
2. 如需预设素材（写作模板、政治分析题手册、数二/英一/827 机制库），把 `presets/` 下的对应文件一并附上。
3. 正常提问做讲解、错因分析或命题拆解，跳过脚本命令；需要记账时让 AI 在回复末尾输出可复制的待导入记录（Markdown / CSV / JSONL 行），由你自行贴进本地表格。纯对话模式下 AI 不会宣称已写入本地文件。

---

## 离线考研工作台与本地学习库

不装 Notion 或任何笔记软件时，用 [kaoyan-dashboard](skills/kaoyan-dashboard/SKILL.md) 可以把各科本地 CSV/JSON/Markdown 只读汇总成单个离线 HTML（默认 `<工作区>/views/dashboard.html`，双击即开，零 CDN 请求）：

```bash
# 查看当前启用科目状态、数量、数据提醒与输入哈希
python -B scripts/dashboard.py inspect --config ./my-kaoyan-data/profile.json

# 生成或按内容摘要增量刷新（跨午夜或任一正文变更才重建）
python -B scripts/dashboard.py build --config ./my-kaoyan-data/profile.json --if-stale
```

- **五个视图**：**今日（`J`）**（已排计划 / 确实到期 / 建议复盘 + 复习雷达 + 动态启用科目卡片）、**学习库（`L`）**（类 Notion 表/卡切换、多条件筛选排序、关键词与「搜正文」、分页、详情抽屉、周复盘无剧透练习与冷却释放日）、**趋势（`Q`）**（20 周学习足迹热力图与近 14 天变化）、**薄弱点（`W`）**（带分母口径的构成条形图，点击直达对应明细）、**资料（`Z`）**（已登记相对资料、报告预览、技能指令与可选外部接入状态）。
- **内置离线 KaTeX 0.19.0**：构建时将 20 个 `.woff2` 字体内联进页面，数学题干与推导离线直接排版，详情抽屉支持一键切换「渲染 / 源码」，单式出错自动回退原文；全局支持深浅色切换、`/` 或 `Ctrl+K` 搜索、`prefers-reduced-motion` 和移动端窄屏排版。
- **只读与安全护栏**：未在 `enabled_subjects` 中启用的目录永不打开；不写学习库、不建锁文件、不触发冷却；输出路径若存在不含生成器标记的同名文件则拒绝覆盖。
- **外部 App 保持可选**：`profile.json` 的 `integrations` 预留了 `notion` / `obsidian` / `anki` 槽位（默认全部关闭），本地文件始终作为唯一权威源。

---

## 15 个技能一览

### 学科复盘（6 个）

| 技能 | 适用范围 | 存储 / 预设 | 接入周练 | 核心能力 |
| --- | --- | --- | :---: | --- |
| [kaoyan-math-review](skills/kaoyan-math-review/SKILL.md) | 数学一 / 二 / 三 | CSV + JSON + `正文/错题`、`题干`、`报告` | 是（按模块分桶，含概率） | 独立验算、跨日二刷；`.store.lock` 并发冲突拦截、哈希防撞命名、`--export-live` 与 `(年份, 卷种)` 双卷估分 |
| [kaoyan-reading](skills/kaoyan-reading/SKILL.md) | 英语一 / 二阅读、完形、新题型、翻译 | `attempts.csv` + `errors.csv` | 是（按 `exam` 隔离冷却） | 唯一键含 `exam`，同键重放保留既有重做状态，强制五字段关联校验与旧表自动备份迁移 |
| [kaoyan-vocab](skills/kaoyan-vocab/SKILL.md) | 英语难词辨认 | `vocab.csv` + `review_log.csv` | 是 | 首轮加回炉状态机、`--count 0` 全量到期选词、`--dry-run` 零落盘、双表原子写入与崩溃恢复 |
| [kaoyan-writing](skills/kaoyan-writing/SKILL.md) | 英语一 / 二大小作文 | `records.csv` + 可选英一 6 套模板 | 仅状态展示 | `essay_check.py` 与 `records.py` 均支持可选 `--exam en1\|en2` 区分英一/英二字数与估分口径，落盘前校验分数（支持 `X/Y` 规范化），统计跳过异常行并打印行号警告 |
| [kaoyan-politics](skills/kaoyan-politics/SKILL.md) | 政治第 1–33 题单选/多选 | `questions.csv` + `attempts.csv` + `summary.md` | 是 | 支持任意自定义习题集书名与模拟卷归档，导出教训汇总并提示待补证据的重做记录 |
| [kaoyan-politics-essay](skills/kaoyan-politics-essay/SKILL.md) | 政治第 34–38 题分析题 | 可选 34 套模板手册 | 否 | 检索模板原文，拆解设问四要素、材料脱抄与四层示范答案，支持草稿六项诊断 |

### 命题研究（5 个）

| 技能 | 适用范围 | 可选预设包 | 核心能力 |
| --- | --- | --- | --- |
| [math-examiner](skills/math-examiner/SKILL.md) | 数学一 / 二 / 三 | [presets/math/math2-2009-2025/](presets/math/math2-2009-2025/) | 拆解条件作用、核心转化、边界与变式；`summarize_csv.py` 支持 `--relaxed` 并阻止跨卷误回退 |
| [english-examiner](skills/english-examiner/SKILL.md) | 英语一 / 二 | [presets/english/english1-2009-2025/](presets/english/english1-2009-2025/) + [英二差异](presets/english/english2-notes/english2-differences.md) | 分析设问原型、取证跨度、干扰项改动与高价值选题 |
| [politics-examiner](skills/politics-examiner/SKILL.md) | 政治 101 | 通用方法论 | 研究概念边界、选项设计与高频考点；套模板写分析题交 `kaoyan-politics-essay` |
| [major-examiner](skills/major-examiner/SKILL.md) | 408 统考及任意院校自命题 | [presets/major/sjtu-827-mse-2015-2025/](presets/major/sjtu-827-mse-2015-2025/) | 还原条件、机制、翻转点与训练动作；统考免填院校名，单卷输入不强做趋势 |
| [kaoyan-hv-analysis](skills/kaoyan-hv-analysis/SKILL.md) | 跨年真题双轴研究 | — | 历时与共时双轴分析，默认输出 Markdown，可选导出离线 HTML 或 PDF |

### 学习工具（4 个）

| 技能 | 适用范围 | 本地产物 | 接入周练 | 核心能力 |
| --- | --- | --- | :---: | --- |
| [study-image-capture](skills/study-image-capture/SKILL.md) | 全科拍照与扫描 PDF | 干净 Markdown + LaTeX | 否 | 去手写、拼页去重并回读核对，供 Obsidian、VS Code 或 Typora 直接打开 |
| [kaoyan-dashboard](skills/kaoyan-dashboard/SKILL.md) | 全启用科目与周复盘 | 单文件离线 `views/dashboard.html` | 只读承接 | 考研工作台（今日/趋势/薄弱点/资料）+ 本地类 Notion 多表检索与抽屉预览，内置离线 KaTeX 0.19.0，零 CDN 零外部 App 依赖 |
| [kaoyan-weekly-review](skills/kaoyan-weekly-review/SKILL.md) | 任意已启用科目组合 | `weekly-review-*.md` + `manifest-*.json` | 调度器 | 独立纯题干白名单防剧透、逐题正文与锚点校验、排他 `-HHMMSS-NN` 命名、独立 `filter_current_exam` 与卷种隔离冷却 |
| [kaoyan-major-recite](skills/kaoyan-major-recite/SKILL.md) | 任意专业课背诵与自评 | `recite-store.json` | 是 | 间隔重复排程、8 元结构化锚点、`expected_version` 跨版本保护、`extra: true` 计划外加练与缺失目录安全只读查询 |

---

## 不同卷种怎么用

- **数学一、数学三**：`kaoyan-math-review` 和 `kaoyan-weekly-review` 已支持 `概率论与数理统计` 模块与 `卷种` 隔离。未配置 `presets.math_index` 时，`math-examiner/scripts/summarize_csv.py` 会直接报错（退出码 `2`），不会误拿数二统计结果凑数；传入自建索引 CSV 时需加 `--relaxed`，输出会标注 `source_csv` 与 `source_origin`。
- **英语二（204）**：`kaoyan-reading` 区分 `en1` / `en2` 并支持 `多项对应` 和 `小标题对应`；`essay_check.py --exam en2` 切换英二字数规则；命题分析自动参考 `english2-differences.md`。
- **408 与其他专业课**：`kaoyan-major-recite` 支持 `exam_code`、`year`、`paper`、`question_no` 等结构化字段，统考可不填院校名。自建真题预设规范见 [presets/README.md](presets/README.md)。
- **政治新年度手册**：把自编手册按 `### [34-1] 标题` 整理后，通过 `--handbook`、`KAOYAN_POLITICS_ESSAY_HANDBOOK` 或 `profile.json` 的 `presets.politics_essay` 切换。

---

## 对话示例

1. **数学错题复盘（`kaoyan-math-review`）**
   「核对这张 2025 数学一概率题草稿，先独立验算再定位第一处偏差。暂时只讲评不写库。」确认后通过 `review_bundle.py` 和 `local_store.py --manifest` 写入错题正文、独立纯题干与索引。
2. **英语一/二分开记录（`kaoyan-reading`）**
   「记录我做的 2024 英语二新题型（多项对应）第 41 题错因，和英语一分开统计重做情况。」
3. **政治分析题调模板（`kaoyan-politics-essay`）**
   「按 34–38 题分析题流程拆解这两张图，调用手册原文并给出四层示范答案与易错边界。」
4. **生成防剧透周练卷（`kaoyan-weekly-review`）**
   「按我的默认配置生成本周周练卷，高数 4、线代 3、概率 3、单词 20、阅读 1、政治 10、408 两题，并校验题面区没有泄露解析或答案。」
5. **刷新本地学习库看板（`kaoyan-dashboard`）**
   「刷新我的本地学习库，生成离线考研工作台网页，方便我在浏览器里筛选数学和阅读的待重做记录。」

---

## 仓库目录

```text
kaoyan-skills/
├── .github/
│   ├── ISSUE_TEMPLATE/                # Bug 报告与改进建议模板
│   ├── PULL_REQUEST_TEMPLATE.md       # PR 检查清单模板
│   └── workflows/verify.yml           # Ubuntu + Windows（Python 3.10/3.11/3.13）+ macOS（3.11）+ Node JS 语法校验
├── assets/
│   └── architecture.svg               # 架构示意图
├── profiles/                          # profile.json 配置模板
│   ├── profile.example.json
│   ├── math1-en1-408.json
│   ├── math3-en2-econ.json
│   └── humanities-en1-no-math.json
├── presets/                           # 可选考种/年份/院校预设包
│   ├── README.md
│   ├── math/math2-2009-2025/
│   ├── english/english1-2009-2025/
│   ├── english/english2-notes/
│   ├── english/writing-en1/
│   ├── politics/essay-2027/
│   └── major/sjtu-827-mse-2015-2025/
├── scripts/
│   ├── dashboard.py                   # kaoyan-dashboard 根目录转发入口
│   ├── init_workspace.py              # 初始化/安全合并 profile.json（含 --with-dashboard、--set-default）
│   ├── shared_plumbing.py             # 跨技能共享的 profile 校验与时区解析权威源码
│   ├── sync_shared.py                 # 同步与防漂移校验共享代码块（--check / --write）
│   ├── verify_repo.py                 # 动态发现 + 隐私/格式/链接/同步/JS 语法门禁 + 全量测试
│   ├── test_repo_tools.py             # 仓库工具、共享模块与门禁单元测试
│   └── test_e2e_scenarios.py          # 6 场景空目录端到端回归测试
├── skills/                            # 15 个独立通用技能
├── .gitattributes                     # 跨平台 LF 换行约定
├── CODE_OF_CONDUCT.md                 # 社区行为准则
├── CONTRIBUTING.md
├── CHANGELOG.md
├── LICENSE
├── SECURITY.md                        # 安全响应与隐私边界说明
└── README.md
```

---

## 依赖说明

| 功能 | 依赖 | 说明 |
| --- | --- | --- |
| 全部复盘、排程、统计、周练与校验脚本 | Python 3.10+ 标准库 | 零第三方 pip 包，离线可用 |
| `kaoyan-dashboard` 离线学习库网页 | Python 3.10+ 标准库 + 随技能内置 KaTeX 0.19.0 | 生成单文件离线 HTML（字体 base64 内联），零 CDN、零 Node 依赖 |
| `md_to_pdf.py --html-only --offline` | Python 标准库 | 零 CDN 外部请求，公式保留 LaTeX 原文 |
| `md_to_pdf.py --html-only`（默认） | 联网访问 jsDelivr CDN | 在浏览器打开时渲染 KaTeX 公式与 marked 排版 |
| `md_to_pdf.py`（PDF 导出） | 本地 Edge / Chrome / Chromium | 支持 `CHROME_PATH`、`BROWSER_PATH` 或 `--browser` 指定 |
| `md_to_pdf.py --check` | 可选 `pymupdf`（`fitz`） | 未安装时跳过自动检查并以退出码 `3` 提示人工目视检查 |

---

## 常见问题

**更新仓库（`git pull`）会不会覆盖我的错题记录？**
不会，前提是个人数据目录放在仓库之外（例如 `./my-kaoyan-data`）。`.gitignore` 也已默认忽略 `profile.json`、`profiles/*.local.json`、`skills/*/data/`、`weekly-reviews/` 和 `.verify-local-patterns.txt`。

**只考两科或手头只有一套单卷真题，也能用吗？**
可以。`init_workspace.py --subjects` 和 `kaoyan-weekly-review` 支持任意子集。命题分析技能在单卷输入时不会强做跨年趋势。

**同日连续生成多套周练会不会互相覆盖？**
不会。`write_build_pair()` 采用排他创建，同秒冲突自动递增 `-HHMMSS-01`、`-HHMMSS-02` 后缀，并且写入失败只清理本次新建的文件。

**Windows 上缺少 `tzdata` 会报错吗？**
不会。时区优先读取 `profile.json` 的 `timezone`；`Asia/Shanghai` 缺少 `tzdata` 时自动回退到 `UTC+8`。

**不装 Notion 怎么直观浏览和筛选自己的学习数据库？**
初始化时加 `--with-dashboard`，再运行 `python -B scripts/dashboard.py build --config ./my-kaoyan-data/profile.json --if-stale`，用浏览器直接打开生成的 `<工作区>/views/dashboard.html` 即可完成多表筛选、公式预览和任务交接；后续如需 Notion / Obsidian / Anki，可通过 `profile.json` 的可选 `integrations` 槽位扩展。

---

## 贡献与许可

- 贡献流程、版权边界与本地校验见 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [presets/README.md](presets/README.md)；安全边界与行为准则见 [SECURITY.md](SECURITY.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 近期修复与变更记录见 [CHANGELOG.md](CHANGELOG.md)。
- 本仓库采用 [MIT License](LICENSE)。
- [skills/kaoyan-hv-analysis](skills/kaoyan-hv-analysis/SKILL.md) 改编自数字生命卡兹克（Khazix）的 [hv-analysis](https://github.com/KKKKhazix/khazix-skills/tree/main/hv-analysis)，原始 MIT 许可保留在 [skills/kaoyan-hv-analysis/LICENSE](skills/kaoyan-hv-analysis/LICENSE)。
- `kaoyan-dashboard` 内置离线 **KaTeX 0.19.0**（JS/CSS 及 20 个 WOFF2 字体），原始 MIT 许可保留在 [skills/kaoyan-dashboard/assets/katex/LICENSE](skills/kaoyan-dashboard/assets/katex/LICENSE)。
- 预设包中的索引、机制总结和模板基于公开大纲与原创归纳编写，不含完整原卷 PDF 或商业解析。正式考试大纲、真题题面、政策表述与评分细则以官方发布为准。
