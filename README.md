<div align="center">

# kaoyan-skills

**面向所有 AI Agent 的考研全科工程化技能套件（14 个技能）**

零外部软件依赖 · 纯本地文件存储 · 内置真题机制库与模板 · 随时替换与扩科

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Skills](https://img.shields.io/badge/Skills-14%20universal-2ea44f.svg)](#完整技能矩阵14-个技能)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20Stdlib-3776ab.svg)](#5-分钟快速开始)
[![Storage](https://img.shields.io/badge/Storage-Local--First%20CSV%2FJSON%2FMD-orange.svg)](#仓库结构)
[![Format](https://img.shields.io/badge/Format-Agent%20Skills-8a2be2.svg)](#1-安装到任意-agent)

</div>

> 复制 `skills/` 下的任意目录即可接入 **Codex**、**Antigravity**、**Claude Code**、**Cursor**、**OpenCode** 或 **Gemini CLI**。无需搭建任何云端笔记、数据库或第三方插件，打开终端和 AI 对话就能跑完「拍照录题 → 错因复盘 → 命题深析 → 跨科周练」整条闭环。

---

## 目录

- [为什么不是普通的“考研 Prompt”？](#为什么不是普通的考研-prompt)
- [14 个技能协同闭环](#14-个技能协同闭环)
- [实战对话示例：一天怎么用起来](#实战对话示例一天怎么用起来)
- [完整技能矩阵（14 个技能）](#完整技能矩阵14-个技能)
- [内置高价值资产与跨科定制指南](#内置高价值资产与跨科定制指南)
- [5 分钟快速开始](#5-分钟快速开始)
- [仓库结构](#仓库结构)
- [常见问题（FAQ）](#常见问题faq)
- [致谢与许可](#致谢与许可)

---

## 为什么不是普通的“考研 Prompt”？

临时粘一段提示词问 AI，聊完就忘、越错越乱、还经常把「你蒙对的」当成「你已经会了」。`kaoyan-skills` 把一整年考研实战里打磨出的复盘纪律、数据约束与命题方法论，固化成了 **Markdown 规范 + Python 标准库确定性脚本 + 内置参考预设**。

| 维度 | 临时聊天 Prompt | kaoyan-skills |
| --- | --- | --- |
| **记忆与排程** | 关掉窗口就丢失上下文，无法追踪二刷与反复薄弱 | 纯本地 CSV / JSON 台账，支持原子写入、幂等重试、答案版本变更自动重排、14 天冷却防重 |
| **诊断严谨度** | 容易替你脑补解题过程，把“蒙对”或“看懂答案”算成掌握 | 脚本级状态门禁：只有证据完整、独立完成且跨日验证才升 `A`；未确认的错因不得写入正式库 |
| **方法与素材** | 只给“多刷题、夯实基础”等通用建议 | 内置写作六套模板与素材库、政治 34 套分析题模板手册、数二 386 题与交大 827 353 题逐题索引及机制库 |
| **环境依赖** | 很多开源学习流强绑特定云端笔记、API Key 或桌面软件 | 零外部软件、零第三方 Python 包，只用 Python 3.10+ 标准库与本地 Markdown / CSV / JSON |
| **客户端兼容** | 绑死某个客户端的私有配置或插件生态 | 纯通用 Agent Skills 格式（标准 `SKILL.md` + `references/` + `scripts/`），跨平台跨客户端即插即用 |

---

## 14 个技能协同闭环

```mermaid
flowchart LR
  IMG["study-image-capture (拍照/扫描转 Markdown + LaTeX)"] --> REV["学科复盘闭环 (数学 / 阅读 / 词汇 / 写作 / 政治 / 专业课)"]
  EX["命题研究方法论 (math / english / politics / major / hv)"] --> REV
  REV --> STORE["纯本地学习库 (CSV / JSON / Markdown)"]
  STORE --> WK["kaoyan-weekly-review (周练生成与 14 天冷却防重)"]
  WK --> REV
```

- **平时做题**：拍照录题 → 提交作答 → 先核对并定位第一处偏差 → 确认个人错因后写入本地库。
- **研究真题**：用各科 `*-examiner` 拆解条件作用与干扰项翻转点；用 `kaoyan-hv-analysis` 做多年跨卷双轴纵横分析。
- **周末复盘**：`kaoyan-weekly-review` 自动从你已启用的科目库按薄弱度抽题，剥离全部答案与诊断字段后生成可打印周练卷。

---

## 实战对话示例：一天怎么用起来

下面 5 个场景可以直接复制改写后发给你的 Agent：

### 场景 1：数学错题二刷 + 旧因追踪（`kaoyan-math-review`）
> 「帮我核对这张 2024 数二第 17 题的手写草稿。先独立验算再定位我第一处偏差，对照我本地错题库看看以前的旧因有没有复发。暂时只讲评，不要写库。」

Agent 会先独立验算、区分“独立做对 / 提示后做对 / 蒙对 / 做错 / 卡住”，给出具体纠正动作；你确认写入后，再经 `review_bundle.py` 校验并落盘到 `local_store.py`。

### 场景 2：英语作文按模板批改 + 查句式撞车（`kaoyan-writing`）
> 「这是我写的 2024 英语一 Part B，按内置模板批改。跑一下字数、方括号残留和高阶句式重复检查，给我估分、逐句修改建议和亮点范文。」

脚本 `essay_check.py` 会先做客观计数和结构检查（支持 `--exam en1` / `--exam en2`），确认后 `records.py` 将问题类型码写入本地 `records.csv` 并提醒近期高频复发问题。

### 场景 3：政治分析题照片拆解 + 模板原文检索（`kaoyan-politics-essay`）
> 「看这两张图，按 34–38 题分析题流程拆解：标出设问四要素、从内置手册调出对应编号原文、做材料脱抄转化，再给一份带 `[①破题][②手册主干][③材料机制][④靶向收尾]` 标签的四层示范答案。」

Agent 会调用 `lookup_template.py --codes ...` 拉出手册原句，避免凭记忆改写踩红线；如果你附带了自己的草稿，还会追加六项自检诊断。

### 场景 4：命题人视角深析真题翻转点（`math-examiner` / `english-examiner` / `major-examiner`）
> 「用命题人视角拆解 2025 数二第 3 题：每个关键条件进入了哪一步？删掉或改掉哪个条件结论会翻转？帮我找出同主线的前后转折题。」

你也可以直接贴自己的英语二、408、经管或法硕真题，按同样的 7 步机制框架拆解干扰项和条件边界。

### 场景 5：周末一键生成跨科周练卷（`kaoyan-weekly-review`）
> 「用我的 `workspace.json` 生成本周周复盘练习卷，我只考数学、英语难词、阅读和政治，帮我把数学配额调成高数 6 道、线代 4 道。」

`weekly_review.py` 自动跳过未启用科目与 14 天冷却期内的已练题，把答案和历史诊断严格隔离到文末分隔线之后，并输出 `weekly-review-YYYY-MM-DD.md` 和 `manifest-YYYY-MM-DD.json`。

---

## 完整技能矩阵（14 个技能）

### 一、学科复盘闭环（7 个）

| 技能 | 适用范围 | 确定性脚本 | 内置参考与能力 | 自定义扩展方式 |
| --- | --- | --- | --- | --- |
| [kaoyan-math-review](skills/kaoyan-math-review/SKILL.md) | 数一 / 数二 / 数三错题核对、二刷、真题归纳与估分 | `review_bundle.py`, `local_store.py`, `test_review_bundle.py` | 诊断与掌握等级标准、数二线代/高数表达边界、机制对照规则、三表纯本地库 | 设置 `KAOYAN_MATH_DATA_DIR`；数一/三按对应考纲直接传入题面 |
| [kaoyan-reading](skills/kaoyan-reading/SKILL.md) | 英一 / 英二阅读、完形、新题型（含多项对应）、翻译复盘 | `stats.py`, `test_stats.py` | 六类根因字典、四模块专项细则、连锁错位 `error_group`、趋势与薄弱单元统计 | 设置 `KAOYAN_READING_DATA_DIR`；可自附翻译讲义对照 |
| [kaoyan-vocab](skills/kaoyan-vocab/SKILL.md) | 用户圈出的难词制卡、英译汉辨认复习、排程与诊断 | `review.py`, `test_review.py` | 词卡规范、首轮 10 词 + 回炉 5 词会话状态机、原子双表写入与崩溃恢复 | 设置 `KAOYAN_VOCAB_DATA_DIR` |
| [kaoyan-writing](skills/kaoyan-writing/SKILL.md) | 英一 / 英二大小作文模板批改、估分、逐句建议与记录 | `essay_check.py`, `records.py`, `test_writing.py` | 2010–2025 主题统计、六套完整写作模板与素材库、六步批改判据 | 设置 `KAOYAN_WRITING_DATA_DIR`；支持自定义模板或无模板批改 |
| [kaoyan-politics](skills/kaoyan-politics/SKILL.md) | 政治单选、多选错题复盘、模拟卷归档与错题总结导出 | `politics.py`, `test_politics.py` | 错因模型、模拟卷照片哈希冻结与原子归档、`export-summary` 导出 `summary.md` | 设置 `KAOYAN_POLITICS_DATA_DIR`；可选填写 `chapter-source.csv` 建章节映射 |
| [kaoyan-politics-essay](skills/kaoyan-politics-essay/SKILL.md) | 政治第 34–38 题分析题拆解、脱抄示范与草稿六项诊断 | `lookup_template.py` | 34 套背诵模板手册（`34-1`～`38-7`）、六大设问动作与路由索引 | 通过 `KAOYAN_POLITICS_ESSAY_HANDBOOK` 或 `--handbook` 一键换新手册 |
| [kaoyan-major-recite](skills/kaoyan-major-recite/SKILL.md) | 任意专业课主观题 / 选择题间隔重复背诵与自评教练 | `review.py`, `test_review.py` | 间隔重复排程、答案版本追踪、理工/408/经管/法学/文史辅导示范、`export-md` | 设置 `KAOYAN_MAJOR_DATA_DIR`；直接录入自备原题与答案 |

### 二、命题研究方法论（5 个）

| 技能 | 适用范围 | 确定性脚本 | 内置预设与参考 | 自定义扩展方式 |
| --- | --- | --- | --- | --- |
| [math-examiner](skills/math-examiner/SKILL.md) | 数学一 / 二 / 三真题条件作用、核心转化、边界与变式 | `summarize_csv.py` | 数二 2009–2025 索引（386 题 / 2550 分）、8 条主线地图、已核机制与勘误 | 加 `--relaxed` 支持数一、数三、子集或自定义章节 CSV |
| [english-examiner](skills/english-examiner/SKILL.md) | 英语一 / 二真题干扰项改动分析、阅读/完形/新题型/翻译/写作审题 | — | 英一 2009–2025 六份题型机制库 + 答案核验表 + 英二差异对照说明 | 直接传入任意年份真题，或新建 `references/presets/english2/` |
| [politics-examiner](skills/politics-examiner/SKILL.md) | 政治 101 概念边界、选项设计、主观题论证与趋势研判 | `summarize_questions.py` | 六条主线、七条可复用观察、历史整理稿陷阱表与官方文献入口 | 传入任意年份题面或 JSON 数组运行去重与考点统计 |
| [major-examiner](skills/major-examiner/SKILL.md) | 任意自命题专业课（408、材料、机械、经管、法硕等）命题机制 | — | 上海交大 827 索引（353 题）、主线地图、已核机制与算例（脱敏示范预设） | 仿照 `references/presets/sjtu-827-mse/` 新增自己的课程预设 |
| [kaoyan-hv-analysis](skills/kaoyan-hv-analysis/SKILL.md) | 跨年真题历时与共时双轴研究、交汇判断与方向排序 | `md_to_pdf.py` | 证据分级框架、四学科观察视角、预测检查清单、KaTeX HTML/PDF 导出 | 默认输出 Markdown；加 `--html-only` 可无需浏览器生成独立 HTML |

### 三、跨科效率工具（2 个）

| 技能 | 核心能力 | 脚本与依赖 |
| --- | --- | --- |
| [kaoyan-weekly-review](skills/kaoyan-weekly-review/SKILL.md) | 可插拔读取各科本地库，按薄弱度与 14 天冷却规则生成周练 Markdown 与防重清单，严格隔离题面与答案 | `weekly_review.py`（纯标准库，内置端到端 `self-test`） |
| [study-image-capture](skills/study-image-capture/SKILL.md) | 将题目照片、截图或扫描 PDF 页转成干净的本地 Markdown + LaTeX 题集，完成去手写、拼页去重与回读核对 | 纯指令规范，输出可直接用 Obsidian / VS Code / Typora 打开 |

---

## 内置高价值资产与跨科定制指南

本仓库已经把自建的核心参考资料脱敏后直接打包进对应技能，同时**绝不包含第三方版权扫描教材、整本辅导书 PDF 或私人学习记录**：

- `skills/kaoyan-writing/references/templates-and-bank.md`：2010–2025 年 16 套英语一 Section III 主题统计、6 套完整写作模板与分类素材库。
- `skills/kaoyan-politics-essay/references/recitation-handbook.md`：5 科共 34 套分析题模板（统一编号 `34-1`～`38-7`，标注高频采分加粗词与易错边界）。
- `skills/math-examiner/references/presets/math2/`：2009–2025 年数学二 386 题逐题标注 CSV、8 条主线演变地图与已核机制/勘误手册。
- `skills/english-examiner/references/presets/english1/`：2009–2025 年英语一 17 套真题的六份分题型深度机制库与已核答案状态表，附 `english2-differences.md`。
- `skills/major-examiner/references/presets/sjtu-827-mse/`：2015–2025 年上海交大 827《材料科学基础》353 题知识点索引 CSV、主线地图与已核机制/算例（已清除全部私人页面 ID 与本地行号）。

### 如果你考的是其他卷种或院校

| 你的考试 | 怎么直接用 |
| --- | --- |
| **数学一 / 数学三** | 复盘直接用 `kaoyan-math-review`（对话注明卷别）；统计自建 CSV 时运行 `python -X utf8 skills/math-examiner/scripts/summarize_csv.py <你的索引.csv> --relaxed`，跳过数二固定章节校验。 |
| **英语二** | 阅读/翻译复盘用 `kaoyan-reading`（已原生支持 `多项对应`、`小标题对应`）；作文检查运行 `essay_check.py <稿件> --part B --exam en2`（150–180 词）；命题分析自动参考 `english2-differences.md`。 |
| **政治新考纲年份** | 把自己的当年分析题手册整理成 `### [34-1] 标题` 结构，通过 `KAOYAN_POLITICS_ESSAY_HANDBOOK` 或 `--handbook` 传入即可直接替换。 |
| **408 / 机械 / 经管 / 法硕等自命题专业课** | 背诵排程直接用 `kaoyan-major-recite`（完全学科无关）；命题研究用 `major-examiner`，想长期沉淀真题可复制 `references/presets/sjtu-827-mse/` 结构新建自己的院校目录。 |

---

## 5 分钟快速开始

### 1. 安装到任意 Agent

先克隆仓库：

```bash
git clone https://github.com/duongxuanyen680-bit/kaoyan-skills.git
```

将 `skills/` 下全部或你需要的技能目录复制到对应客户端的技能发现路径：

| 客户端 | 推荐目录 |
| --- | --- |
| **通用工作区标准** | `<your-workspace>/.agents/skills/` |
| **Codex** | `~/.codex/skills/` |
| **Antigravity / Gemini** | `~/.gemini/config/skills/` 或 `<your-workspace>/.agents/skills/` |
| **Claude Code** | `~/.claude/skills/` 或 `<your-workspace>/.claude/skills/` |
| **Cursor** | `<your-workspace>/.cursor/skills/` |

> **小提示**：不需要全部装上。比如只用 AI 批改作文和背难词，只复制 `kaoyan-writing` 和 `kaoyan-vocab` 两个文件夹也能独立工作。

### 2. 一键初始化本地学习数据目录

建议把你的个人学习记录放在**技能仓库目录之外**，以后 `git pull` 更新技能也不会影响自己的错题本和词库：

```bash
python -X utf8 scripts/init_workspace.py --dir ./my-kaoyan-data
```

只备考部分科目时可用 `--subjects` 自由裁剪：

```bash
python -X utf8 scripts/init_workspace.py --dir ./my-kaoyan-data --subjects math,vocab,reading,writing
```

初始化后会生成独立的 `data/` 子目录、`weekly-reviews/` 输出目录和一份可直接给周复盘引擎使用的 `workspace.json`。

### 3. 可选环境变量

所有有状态技能都会按 `CLI 参数 > 环境变量 > 技能默认 data/` 解析路径：

| 环境变量 | 作用 |
| --- | --- |
| `KAOYAN_MATH_DATA_DIR` | 数学错题库目录（含三张 CSV、`记录快照.json` 与 `正文/`） |
| `KAOYAN_VOCAB_DATA_DIR` | 英语难词库目录（`vocab.csv`、`review_log.csv`） |
| `KAOYAN_READING_DATA_DIR` | 英语阅读/完形/新题型/翻译复盘目录（`attempts.csv`、`errors.csv`） |
| `KAOYAN_WRITING_DATA_DIR` | 英语写作练习记录目录（`records.csv`，兼容 `WRITING_DATA_DIR`） |
| `KAOYAN_POLITICS_DATA_DIR` | 政治错题根目录（`data/`、`inbox/`、`processed/`、`config.json`） |
| `KAOYAN_MAJOR_DATA_DIR` | 专业课背诵台账目录（`recite-store.json`） |
| `KAOYAN_POLITICS_ESSAY_HANDBOOK` | 覆盖内置政治 34 套分析题模板手册路径 |
| `CHROME_PATH` | 指定 Chrome / Edge / Chromium 路径，供 `kaoyan-hv-analysis/scripts/md_to_pdf.py` 打印 PDF（仅生成 HTML 时加 `--html-only` 无需浏览器） |

### 4. 运行自动化自检门禁

仓库自带一条龙校验脚本 `scripts/verify_repo.py`，会在隔离临时目录中校验隐私脱敏、无硬编码路径、UTF-8 无 BOM 编码、YAML frontmatter、Markdown 相对链接，并跑完所有单元测试和命令行烟雾测试：

```bash
python -B scripts/verify_repo.py --scope all
```

---

## 仓库结构

```text
kaoyan-skills/
├── README.md
├── LICENSE                            # MIT License
├── .gitignore                         # 自动忽略个人 data/、workspace.json、缓存与备份
├── config/
│   └── workspace.example.json         # 跨科配置与周练配额示例
├── scripts/
│   ├── init_workspace.py              # 一键初始化纯本地学习目录与 workspace.json
│   └── verify_repo.py                 # 静态隐私/格式/链接门禁 + 全量隔离测试套件
└── skills/
    ├── kaoyan-math-review/            # 数学复盘与本地库
    ├── kaoyan-reading/                # 英语阅读/完形/新题型/翻译复盘
    ├── kaoyan-vocab/                  # 英语难词制卡与辨认复习
    ├── kaoyan-writing/                # 英语作文批改（内置六套模板与素材库）
    ├── kaoyan-politics/               # 政治选择题复盘与模拟卷归档
    ├── kaoyan-politics-essay/         # 政治分析题拆解（内置 34 套模板手册）
    ├── kaoyan-major-recite/           # 通用专业课背诵与间隔重复教练
    ├── math-examiner/                 # 数学命题人（内置数二 386 题预设）
    ├── english-examiner/              # 英语命题人（内置英一机制库 + 英二差异）
    ├── politics-examiner/             # 政治 101 命题人
    ├── major-examiner/                # 通用专业课命题人（内置交大 827 示范预设）
    ├── kaoyan-hv-analysis/            # 考研真题横纵分析与方向排序
    ├── kaoyan-weekly-review/          # 可插拔多科周练生成与答案隔离校验
    └── study-image-capture/           # 照片/扫描 PDF 转本地 Markdown + LaTeX 题集
```

---

## 常见问题（FAQ）

**Q：完全不用任何云端笔记软件也能用吗？**
可以。所有技能默认只读写本地 CSV、JSON 和 Markdown 文件。生成的题集、总结和周练卷都可以直接用 VS Code、Obsidian、Typora 或浏览器查看与打印。

**Q：以后 `git pull` 更新仓库，会不会覆盖我的错题记录？**
不会。只要按[第 2 步](#2-一键初始化本地学习数据目录)把数据放在仓库外并通过 `KAOYAN_*_DATA_DIR` 或 `workspace.json` 引用，你的记录与仓库代码完全解耦；同时 `.gitignore` 也已默认屏蔽 `skills/*/data/` 与 `workspace.json`。

**Q：在 macOS 或 Linux 上能直接跑吗？**
所有脚本均仅使用 Python 3.10+ 标准库与 `pathlib` 路径处理，支持 Windows / macOS / Linux。`kaoyan-hv-analysis/scripts/md_to_pdf.py` 同样支持三平台自动探测 Chrome/Edge/Chromium，或加 `--html-only` 脱离浏览器输出 HTML。

**Q：欢迎提交其他专业课或数一/三/英二的预设包吗？**
非常欢迎。只需按 `skills/major-examiner/references/presets/sjtu-827-mse/` 或 `skills/math-examiner/references/presets/math2/` 的结构提交脱敏后的公开索引与机制总结，不要夹带扫描教材、盗版题库或个人隐私路径，提交前跑通 `python -B scripts/verify_repo.py --scope all` 即可。

---

## 致谢与许可

- 本仓库主许可为 [MIT License](LICENSE)。
- [skills/kaoyan-hv-analysis](skills/kaoyan-hv-analysis/SKILL.md) 改编自数字生命卡兹克（Khazix）的开源项目 [hv-analysis](https://github.com/KKKKhazix/khazix-skills/tree/main/hv-analysis)，其原始 MIT 许可与版权声明完整保留在 [skills/kaoyan-hv-analysis/LICENSE](skills/kaoyan-hv-analysis/LICENSE)。
- 内置的历年考点索引、机制总结与模板仅供学习方法参考与自检练习；正式考试大纲、真题原卷、政策表述与评分细则请以官方发布为准。
