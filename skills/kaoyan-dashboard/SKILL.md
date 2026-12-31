---
name: kaoyan-dashboard
description: 将本地各科复盘库（数学、阅读、难词、写作、政治、专业课与周复盘卷）只读聚合为纯离线、零 CDN、内置 KaTeX 的单文件网页版「考研工作台 · 学习库」，提供今日安排、类 Notion 多表筛选与抽屉预览、学习趋势、薄弱点下钻和资料入口。仅用于只读可视化浏览；如需按配额与冷却抽题生成新周练卷或管理写回，请使用 kaoyan-weekly-review。零外部 App 依赖，可选预留 Notion/Obsidian/Anki 配置位。
---

# 考研工作台与本地学习库

纯本地、只读地读取活动 `profile.json` 指向的各科权威目录，生成可双击打开的单文件 HTML（`<工作区>/views/dashboard.html`）。不依赖 Notion、Obsidian、网络 CDN 或常驻后台服务，也不会改动任何学习记录或触发冷却。

内置离线 **KaTeX 0.19.0**（MIT 许可）及全部 WOFF2 字体（构建时 base64 内联），数学题干与深讲推导离线直接排版，并支持在详情抽屉一键切换「渲染 / 源码」。

## 快速命令

```bash
# 只读检查各启用科目状态、数量、数据提醒与输入哈希
python -B scripts/dashboard.py inspect [--config <profile.json>] [--now YYYY-MM-DD] [--format json|text]

# 生成或按内容摘要增量更新离线单页 HTML（默认输出到 <工作区>/views/dashboard.html）
python -B scripts/dashboard.py build [--config <profile.json>] [--output <path>] [--if-stale] [--now YYYY-MM-DD]

# 在隔离临时目录运行自测
python -B scripts/dashboard.py self-test
```

全仓安装时也可直接从仓库根运行 `python -B scripts/dashboard.py <子命令>`。初始化新工作区请运行：

```bash
python -B scripts/init_workspace.py --dir <工作区> --with-dashboard --set-default [--exam-date YYYY-MM-DD]
```

即可补齐默认 `dashboard` 与禁用态 `integrations` 配置段，并可选开启考试倒计时。

**环境变量覆盖**：配置发现顺序为 `--config` → `KAOYAN_PROFILE` → `./profile.json` → `KAOYAN_PROFILE_POINTER`（默认 `~/.config/kaoyan-skills/active-profile.json`）。单科目录支持以下 7 个环境变量覆盖（仅对 `enabled_subjects` 中已启用科目生效）：`KAOYAN_MATH_DATA_DIR`、`KAOYAN_VOCAB_DATA_DIR`、`KAOYAN_READING_DATA_DIR`、`KAOYAN_WRITING_DATA_DIR`、`WRITING_DATA_DIR`、`KAOYAN_POLITICS_DATA_DIR`、`KAOYAN_MAJOR_DATA_DIR`。

**纯聊天模式说明**：生成单文件 HTML 看板需要本地 Python 环境执行 `scripts/dashboard.py`。在无本地命令执行的纯聊天环境中，无法渲染 HTML 看板，请直接上传或粘贴本地 CSV / Markdown 记录由对话直接核查统计。

## 五个视图

- **今日（`J`）**：按「已排计划 / 确实到期 / 建议复盘」分组展示下一步任务（勾选仅存浏览器 `localStorage`，不写学习库），附复习雷达与动态启用科目卡片。
- **学习库（`L`）**：类 Notion 多表工作台（表格/卡片切换、卷种/状态/分组筛选、多列排序、关键词与「搜正文」、分页、详情抽屉、KaTeX 公式渲染与源码切换、一键复制交给原技能的精准指令）。内置「周复盘」子页，展示配对卷、冷却释放日和无剧透练习视图。
- **趋势（`Q`）**：连续学习天数、20 周学习足迹热力图及各科近 14 天变化（数学明确标注为当前快照日期分布）。
- **薄弱点（`W`）**：按科目与分母口径展示构成条形图，点击任意条目直达学习库对应的精确明细集合。
- **资料（`Z`）**：已登记相对资料、本地报告预览、常用技能指令、数据健康提醒，以及可选外部接入（Notion / Obsidian / Anki，默认全关）状态。

## 交给其他技能

看板不写台账。用户点「复制指令」后，交接内容是交接指令和台账自己的题目键：

| 接手技能 | 题目键 |
| --- | --- |
| `kaoyan-math-review` | 卷种 + 题目标题。指令里没有唯一标识，接手方先到台账查出唯一的 `题目标识` |
| `kaoyan-reading` | 卷别 + 年份 + 模块 + 单元 + 题号。新题型的指令里没有 `variant`，接手方从台账补上 |
| `kaoyan-vocab` | 词头 |
| `kaoyan-writing` | 作文记录的标题，对应 `records.csv` 的年份与 Part |
| `kaoyan-politics` | `question_id` |
| `kaoyan-major-recite` | `question_id`，另带答案版本 |
| `kaoyan-weekly-review` | 周练文件后缀 + 题目锚点，专业课题另带答案版本 |

不要交出看板内部的成员编号（如 `major-0`）。它只是本次构建的序号，台账新增题目后就会指向别的题。

## 数据安全与边界

- **严格只读**：绝不创建空 CSV、新计划、锁文件或冷却记录；未出现在 `enabled_subjects` 中的科目目录不会被扫描。
- **显式配置失败即停**：`--config` 或 `KAOYAN_PROFILE` 无效时直接报错退出，绝不回退默认库。
- **防覆盖**：输出路径已有同名文件但不含本生成器标记时拒绝覆盖（退出码 2）。
- **防剧透说明**：私人版完整 HTML 内含复盘正文，仅供本人浏览，不要直接作为无答案试卷分发。
- 详细字段与指标口径见 [data-and-view-contract.md](references/data-and-view-contract.md)。
