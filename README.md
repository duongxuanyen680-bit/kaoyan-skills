<div align="center">

# kaoyan-skills

**面向所有 AI Agent 的考研全科工程化技能套件（14 个通用技能）**

三层解耦架构 · 纯本地文件存储 · 零外部软件依赖 · 支持数一/二/三、英一/二与任意专业课

[![Verify](https://github.com/duongxuanyen680-bit/kaoyan-skills/actions/workflows/verify.yml/badge.svg)](https://github.com/duongxuanyen680-bit/kaoyan-skills/actions/workflows/verify.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Skills](https://img.shields.io/badge/Skills-14%20universal-2ea44f.svg)](#完整技能矩阵14-个技能)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20Stdlib-3776ab.svg)](#依赖说明)
[![Storage](https://img.shields.io/badge/Storage-Local--First%20CSV%2FJSON%2FMD-orange.svg)](#仓库结构)

</div>

> 复制 `skills/` 下任意目录即可接入 **Codex**、**Antigravity**、**Claude Code**、**Cursor**、**OpenCode** 或 **Gemini CLI**；不想配环境也能只贴 `SKILL.md` + `references/` 到纯对话窗口直接使用。无需云端笔记或数据库，打开终端和 AI 对话就能跑通「拍照录题 → 错因复盘 → 命题深析 → 跨科周练」完整闭环。

---

## 目录

- [为什么不是普通的“考研 Prompt”？](#为什么不是普通的考研-prompt)
- [三层架构与协同闭环](#三层架构与协同闭环)
- [5 分钟快速开始](#5-分钟快速开始)
- [纯对话（无 CLI）降级用法](#纯对话无-cli降级用法)
- [能力矩阵：哪些直接可用、哪些接周练](#能力矩阵哪些直接可用哪些接周练)
- [完整技能矩阵（14 个技能）](#完整技能矩阵14-个技能)
- [其他卷种、院校与预设扩展](#其他卷种院校与预设扩展)
- [实战对话示例](#实战对话示例)
- [仓库结构](#仓库结构)
- [依赖说明](#依赖说明)
- [常见问题（FAQ）](#常见问题faq)
- [参与贡献与更新记录](#参与贡献与更新记录)
- [致谢与许可](#致谢与许可)

---

## 为什么不是普通的“考研 Prompt”？

临时粘贴提示词聊完就忘，还容易把「蒙对的」「看懂解析的」误判成已经掌握。`kaoyan-skills` 把考研复盘里的诊断纪律、跨卷隔离、排程防重和命题分析法固化成了 **通用规范 (`skills/`) + 可选预设包 (`presets/`) + 统一配置 (`profiles/`) + Python 标准库脚本**。

| 维度 | 临时聊天 Prompt | kaoyan-skills |
| --- | --- | --- |
| **记忆与排程** | 关窗即丢上下文，无法追踪二刷 | 纯本地 CSV / JSON 台账，原子写入、幂等重试、答案版本变更重排、可配置冷却窗口 |
| **跨卷与防覆盖** | 同年份英一/英二、408 跨年同题号极易撞车 | 英语按 `exam` 隔离、数学支持 `卷种` 与 `(年份, 卷种)` 估分键、专业课支持 8 元结构化锚点并拒绝静默覆盖 |
| **防提前剧透** | 经常直接把解析塞进练习题面 | 周练严格采用独立纯题干白名单（`正文/题干/` → CSV `题干` → `## 原题`/`### 原题`），自动拦截 `#### 完整推导`、`**深讲**`、`### 作答记录` |
| **配置体验** | 每次开新对话都要重新报路径 | 统一 `profile.json` + 活动配置指针，一次 `--set-default`，所有有状态技能自动定位你的库和时区 |
| **环境依赖** | 常见方案强绑特定云端笔记或桌面软件 | 核心脚本 100% Python 3.10+ 标准库；零第三方必装包，可选功能均支持离线降级 |

---

## 三层架构与协同闭环

仓库采用 **`skills/` + `presets/` + `profiles/`** 三层解耦设计：

```mermaid
flowchart TB
  subgraph P["profiles/（你的考种组合与路径指针）"]
    PF["profile.json（数一/二/三 · 英一/二 · 专业课 · 时区 · 配额）"]
  end
  subgraph S["skills/（通用核心：14 个独立技能，无硬编码卷种）"]
    IMG["study-image-capture"]
    REV["7 个学科复盘与背诵技能"]
    EX["5 个命题分析与横纵研究技能"]
    WK["kaoyan-weekly-review"]
  end
  subgraph R["presets/（可选预设包：按考种/年份/院校挂载）"]
    PM["math2 / english1 / english2-notes / writing-en1 / politics-essay-2027 / sjtu-827-mse"]
  end
  subgraph D["仓库外个人数据目录（如 ../my-kaoyan-data）"]
    ST["CSV / JSON / 正文 / 题干 / 报告 / 周练卷"]
  end
  PF -.->|"自动发现路径与默认配额"| REV
  PF -.-> WK
  R -.->|"按需挂载，缺失时自动降级"| REV
  R -.-> EX
  IMG --> REV
  EX --> REV
  REV --> ST
  ST -->|"纯题干白名单 + 冷却防重"| WK
  WK --> REV
```

---

## 5 分钟快速开始

### 1. 克隆仓库并安装技能

```bash
git clone https://github.com/duongxuanyen680-bit/kaoyan-skills.git
```

将 `skills/` 下全部或你需要的技能目录复制到对应客户端目录（每个技能均可独立复制运行）：

| 客户端 | 推荐目录 |
| --- | --- |
| **通用工作区标准** | `<your-workspace>/.agents/skills/` |
| **Codex** | `~/.codex/skills/` 或 `<your-workspace>/.codex/skills/` |
| **Antigravity / Gemini** | `~/.gemini/config/skills/`、`~/.gemini/antigravity/skills/` 或 `<your-workspace>/.agents/skills/` |
| **Claude Code** | `~/.claude/skills/` 或 `<your-workspace>/.claude/skills/` |
| **Cursor** | `<your-workspace>/.cursor/skills/` |

> 如果你只打算练作文和背单词，只复制 `kaoyan-writing` 和 `kaoyan-vocab` 即可独立运行，不需要安装其他技能或 `presets/`。

### 2. 初始化个人数据目录（**务必放在仓库目录之外**）

> **重要提醒**：请不要把个人错题本、词库或 `profile.json` 放进技能目录或克隆出来的仓库内部，否则以后升级或重装技能时可能被覆盖。

按你的考试组合一键初始化并设为默认活动配置（`--set-default` 会写入活动配置指针，之后所有新会话无需再手动设置环境变量）：

```bash
# 示例 A：数一 + 英一 + 408 统考（无需填院校名）
python -B kaoyan-skills/scripts/init_workspace.py --dir ./my-kaoyan-data \
  --subjects math,vocab,reading,writing,politics,major \
  --math-exam 数学一 --english-exam en1 --major-name 408 --set-default

# 示例 B：数三 + 英二 + 经济学
python -B kaoyan-skills/scripts/init_workspace.py --dir ./my-kaoyan-data \
  --subjects math,vocab,reading,writing,politics,major \
  --math-exam 数学三 --english-exam en2 --major-name 经济学 --set-default

# 示例 C：不考数学的文科组合
python -B kaoyan-skills/scripts/init_workspace.py --dir ./my-kaoyan-data \
  --subjects vocab,reading,writing,politics,major \
  --english-exam en1 --major-name 文史综合 --set-default
```

初始化后会生成 `data/`、`weekly-reviews/` 和统一的 `profile.json`。再次运行 `init_workspace.py --dir ./my-kaoyan-data` 会**保留你已修改的配额、路径和默认值**，只补齐新增科目或缺失字段。现成组合模板见 [profiles/](profiles/)。

### 3. 配置发现与可选环境变量

所有有状态技能统一按以下顺序解析配置与路径：

`CLI 参数 > 单科环境变量 > 活动 profile.json（KAOYAN_PROFILE → ./profile.json → 指针 ~/.config/kaoyan-skills/active-profile.json） > <skill>/data`

| 环境变量 | 作用 |
| --- | --- |
| `KAOYAN_PROFILE` | 显式指定某份 `profile.json`（临时切换多套考试组合） |
| `KAOYAN_PROFILE_POINTER` | 覆盖默认指针路径（默认 `~/.config/kaoyan-skills/active-profile.json`） |
| `KAOYAN_MATH_DATA_DIR` / `KAOYAN_VOCAB_DATA_DIR` / `KAOYAN_READING_DATA_DIR` | 单独覆盖对应科目数据目录 |
| `KAOYAN_WRITING_DATA_DIR` / `KAOYAN_POLITICS_DATA_DIR` / `KAOYAN_MAJOR_DATA_DIR` | 单独覆盖写作（兼容 `WRITING_DATA_DIR`）、政治、专业课目录 |
| `KAOYAN_MATH_INDEX_CSV` | 覆盖 `math-examiner/scripts/summarize_csv.py` 默认读取的真题索引 CSV |
| `KAOYAN_POLITICS_ESSAY_HANDBOOK` | 覆盖 `kaoyan-politics-essay` 默认调取的模板手册路径 |
| `CHROME_PATH` | 指定 Chrome / Edge / Chromium 路径，供 `md_to_pdf.py` 导出 PDF |

### 4. 运行自动化自检门禁

```bash
python -B scripts/verify_repo.py --scope all
```

包含动态技能发现、BOM-free UTF-8、通用隐私路径扫描（可在本地添加被忽略的 `.verify-local-patterns.txt`）、相对链接检查、6 套单测、冒烟检查与 **4 场景端到端回归测试**（`数一+英一+408`、`数三+英二+经管`、`无数学文科组合`、`仅装写作与词汇`）。

---

## 纯对话（无 CLI）降级用法

没有本地终端、Python 或只使用网页版 AI 对话时，也可以直接使用仓库的方法论资产：

1. 将目标技能的 `SKILL.md` 与 `references/` 内相关文档作为对话附件上传（或粘贴核心规则）；
2. 若使用预设模板（如写作六套模板、政治 34 套手册、数二/英一/827 机制库），一并附上 `presets/` 下对应文件；
3. 按普通问答执行讲解、错因分析、模板拆解与命题边界检查；此时跳过所有脚本入账命令，改为让 AI 在对话末尾输出一条结构化 Markdown/CSV 行，由你自行复制到本地笔记表格中。

---

## 能力矩阵：哪些直接可用、哪些接周练

| 技能 | 直接讲评/拆题 | 内置可选预设包 | 本地持久化 | 接入 `kaoyan-weekly-review` |
| --- | :---: | :---: | :---: | :---: |
| `kaoyan-math-review` | 支持 | — | CSV + JSON + `正文/错题` + `正文/题干` + `正文/报告` | 接入（按模块动态分桶，支持概率统计） |
| `kaoyan-reading` | 支持 | — | `attempts.csv` + `errors.csv`（按 `exam` 隔离） | 接入（按 `exam` 独立冷却） |
| `kaoyan-vocab` | 支持 | — | `vocab.csv` + `review_log.csv` | 接入 |
| `kaoyan-writing` | 支持 | 英语一 6 套模板与素材库 | `records.csv` | 仅状态展示（不抽入周练卷） |
| `kaoyan-politics` | 支持 | 可选映射表样例 | `questions.csv` + `attempts.csv` + `summary.md` | 接入 |
| `kaoyan-politics-essay` | 支持 | 34 套分析题模板手册 | —（按题输出） | — |
| `kaoyan-major-recite` | 支持 | — | `recite-store.json`（8 元防撞锚点） | 接入 |
| `math-examiner` | 支持 | 数二 2009–2025（386 题） | — | — |
| `english-examiner` | 支持 | 英一 2009–2025 + 英二差异 | — | — |
| `politics-examiner` | 支持 | 六主线与来源说明 | — | — |
| `major-examiner` | 支持 | 交大 827（353 题示范） | — | — |
| `kaoyan-hv-analysis` | 支持 | — | 可选导出 HTML / PDF | — |
| `kaoyan-weekly-review` | — | — | `weekly-review-*.md` + `manifest-*.json` | 核心调度器 |
| `study-image-capture` | 支持 | — | 输出干净 Markdown + LaTeX | — |

---

## 完整技能矩阵（14 个技能）

### 一、学科复盘与背诵闭环（7 个）

| 技能 | 适用范围 | 核心脚本 | 要点说明 |
| --- | --- | --- | --- |
| [kaoyan-math-review](skills/kaoyan-math-review/SKILL.md) | 数学一 / 二 / 三 | `review_bundle.py`, `local_store.py`, `test_review_bundle.py` | 支持 `高等数学`、`线性代数`、`概率论与数理统计` 与 `卷种` 字段；`--manifest` 一键原子落盘错题正文、独立纯题干与报告；估分按 `(年份, 卷种)` 共存 |
| [kaoyan-reading](skills/kaoyan-reading/SKILL.md) | 英语一 / 二（阅读、完形、新题型、翻译） | `stats.py`, `test_stats.py` | 唯一键含 `exam`（`en1`/`en2`/`待确认`），支持旧表自动备份迁移与 `--exam` 重做更新；补全 6 种新题型及英二 `多项对应`/`小标题对应` 示例 |
| [kaoyan-vocab](skills/kaoyan-vocab/SKILL.md) | 英语难词辨认复习 | `review.py`, `test_review.py` | 词卡规范、首轮 + 回炉状态机、双表原子写入与崩溃恢复；默认批大小读取 `profile.json` |
| [kaoyan-writing](skills/kaoyan-writing/SKILL.md) | 英语一 / 二大小作文 | `essay_check.py`, `records.py`, `test_writing.py` | 区分 `--exam en1/en2` 字数范围、查方括号残留与句式重复；无预设时自动降级为无模板通用批改 |
| [kaoyan-politics](skills/kaoyan-politics/SKILL.md) | 政治第 1–33 题单选/多选 | `politics.py`, `test_politics.py` | 支持任意习题集与模拟卷照片冻结归档、`export-summary` 导出总结；与 `kaoyan-politics-essay`（主观题）明确分工 |
| [kaoyan-politics-essay](skills/kaoyan-politics-essay/SKILL.md) | 政治第 34–38 题分析题 | `lookup_template.py` | 按 `--handbook` → 环境变量 → `profile.json` → `presets/politics/essay-2027/` 检索原文；与 `politics-examiner`（命题规律研究）明确分工 |
| [kaoyan-major-recite](skills/kaoyan-major-recite/SKILL.md) | 任意专业课间隔重复背诵 | `review.py`, `test_review.py` | 支持 `exam_code`/`year`/`paper`/`question_no` 等结构化锚点防跨年覆盖；缺失目录可安全执行只读 `inspect`/`diff`/`export-md` |

### 二、命题研究方法论（5 个）

| 技能 | 适用范围 | 核心脚本 | 预设挂载 |
| --- | --- | --- | --- |
| [math-examiner](skills/math-examiner/SKILL.md) | 数学一 / 二 / 三条件与边界分析 | `summarize_csv.py` | [presets/math/math2-2009-2025/](presets/math/math2-2009-2025/)（数一/三加 `--relaxed`） |
| [english-examiner](skills/english-examiner/SKILL.md) | 英语一 / 二干扰项与审题分析 | — | [presets/english/english1-2009-2025/](presets/english/english1-2009-2025/) + [english2-differences.md](presets/english/english2-notes/english2-differences.md) |
| [politics-examiner](skills/politics-examiner/SKILL.md) | 政治 101 概念边界与变式研究 | `summarize_questions.py` | 通用方法论（主观题实战套模板交 `kaoyan-politics-essay`） |
| [major-examiner](skills/major-examiner/SKILL.md) | 408 统考与任意院校自命题 | — | [presets/major/sjtu-827-mse-2015-2025/](presets/major/sjtu-827-mse-2015-2025/)（统考免填院校名） |
| [kaoyan-hv-analysis](skills/kaoyan-hv-analysis/SKILL.md) | 跨年真题双轴纵横分析 | `md_to_pdf.py` | 默认 Markdown；`--html-only`（CDN）或 `--html-only --offline`（零 CDN 离线） |

### 三、跨科效率工具（2 个）

| 技能 | 核心能力 |
| --- | --- |
| [kaoyan-weekly-review](skills/kaoyan-weekly-review/SKILL.md) | 自动读活动 `profile.json`、`math_modules` 动态分桶、严格纯题干白名单防剧透、卷种隔离冷却防重，支持任意科目子集 |
| [study-image-capture](skills/study-image-capture/SKILL.md) | 将题目照片、截图或扫描 PDF 页转成干净的本地 Markdown + LaTeX 题集，完成去手写与拼页去重 |

---

## 其他卷种、院校与预设扩展

所有预设包集中在仓库根目录 [presets/](presets/README.md)，与 `skills/` 通用内核完全分离：

- **数学一 / 数学三**：`kaoyan-math-review` 和 `kaoyan-weekly-review` 已原生支持 `概率论与数理统计` 与 `卷种` 隔离；初始化时指定 `--math-exam 数学一` 或 `数学三` 不会误挂数二索引。自建索引 CSV 后运行 `summarize_csv.py <你的索引.csv> --relaxed`。
- **英语二（204）**：`kaoyan-reading` 原生区分 `en1` / `en2` 并支持 `多项对应`、`小标题对应`；`essay_check.py --exam en2` 切换英二字数规则；命题分析参考 `english2-differences.md`。
- **408 / 经管 / 法硕 / 其他院校专业课**：`kaoyan-major-recite` 支持统考免院校名与跨年同题号防撞；想自建真题索引可参考 [presets/README.md](presets/README.md)。
- **政治新考纲年份**：把自编手册按 `### [34-1] 标题` 整理后，通过 `--handbook`、`KAOYAN_POLITICS_ESSAY_HANDBOOK` 或 `profile.json` 的 `presets.politics_essay` 切换。

---

## 实战对话示例

1. **数学错题二刷（`kaoyan-math-review`）**
   > 「核对这张 2025 数学一概率题草稿，先独立验算再定位第一处偏差，暂时只讲评不写库。」确认后经 `review_bundle.py` → `local_store.py --manifest` 自动写入错题正文、独立纯题干与索引。
2. **英语二新题型 + 英语一对照（`kaoyan-reading`）**
   > 「记录我做的 2024 英语二新题型（多项对应）第 41 题错因，并和英语一分开统计重做情况。」
3. **政治分析题调模板（`kaoyan-politics-essay`）**
   > 「按 34–38 题分析题流程拆解这两张图，调用手册原文并给出四层示范答案与边界提醒。」
4. **一键生成防剧透周练卷（`kaoyan-weekly-review`）**
   > 「按我的默认配置生成本周周练卷，只抽高数 4、线代 3、概率 3、单词 20、阅读 1、政治 10、408 两题，并校验题面区没有提前泄露解析。」

---

## 仓库结构

```text
kaoyan-skills/
├── .github/workflows/verify.yml       # Ubuntu + Windows (Python 3.11) CI
├── README.md
├── CONTRIBUTING.md                    # 贡献规范与三层目录边界
├── CHANGELOG.md                       # 版本变更记录
├── LICENSE                            # MIT License
├── profiles/                          # 统一 profile.json 配置模板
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
│   ├── init_workspace.py              # 初始化/安全合并 profile.json 与 --set-default
│   ├── verify_repo.py                 # 动态发现 + 隐私/格式/链接门禁 + 全量测试
│   └── test_e2e_scenarios.py          # 4 场景空目录端到端回归测试
└── skills/                            # 14 个独立通用技能（可单独复制使用）
```

---

## 依赖说明

| 功能 | 依赖 | 说明 |
| --- | --- | --- |
| 全部复盘、排程、统计、周练与校验脚本 | **Python 3.10+ 标准库** | 零第三方 pip 包，离线可用 |
| `md_to_pdf.py --html-only --offline` | Python 标准库 | 零 CDN 外部请求，公式保留 LaTeX 原文 |
| `md_to_pdf.py --html-only`（默认） | 联网访问 jsDelivr CDN | 在浏览器打开时渲染 KaTeX 公式与 marked 排版 |
| `md_to_pdf.py`（PDF 导出） | 本地 Edge / Chrome / Chromium | 支持 `CHROME_PATH` 或 `--browser` 指定 |
| `md_to_pdf.py --check` | 可选 `pymupdf`（`fitz`） | 未安装时跳过自动检查并以退出码 `3` 提示人工目视检查 |

---

## 常见问题（FAQ）

**Q：升级仓库（`git pull`）会不会覆盖我的错题库？**
不会，前提是你按第 2 步把个人数据目录放在仓库之外（例如 `./my-kaoyan-data`）。仓库 `.gitignore` 也默认忽略 `profile.json`、`profiles/*.local.json`、`skills/*/data/`、`weekly-reviews/` 和 `.verify-local-patterns.txt`。

**Q：只有 2 科或只有 1 套单卷真题，还能用吗？**
可以。`init_workspace.py --subjects` 和 `kaoyan-weekly-review` 都支持任意子集；命题分析技能在单卷输入时不会强行推演跨年趋势。

**Q：Windows 上没有安装 `tzdata` 会报错吗？**
不会。时区优先使用 `profile.json` 的 `timezone` 字段；`Asia/Shanghai` 在缺失 `tzdata` 时自动回退到 `UTC+8`。

---

## 参与贡献与更新记录

- 贡献流程、版权边界与本地校验请见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [presets/README.md](presets/README.md)。
- 近期修复与架构变更记录请见 [CHANGELOG.md](CHANGELOG.md)。

---

## 致谢与许可

- 本仓库主许可为 [MIT License](LICENSE)。
- [skills/kaoyan-hv-analysis](skills/kaoyan-hv-analysis/SKILL.md) 改编自数字生命卡兹克（Khazix）的开源项目 [hv-analysis](https://github.com/KKKKhazix/khazix-skills/tree/main/hv-analysis)，其原始 MIT 许可完整保留在 [skills/kaoyan-hv-analysis/LICENSE](skills/kaoyan-hv-analysis/LICENSE)。
- 预设包中的索引、机制总结与模板均基于公开大纲与原创归纳编写（不含完整原卷 PDF 或商业解析），正式考试大纲、真题题面、政策表述与评分细则请以官方发布为准。
