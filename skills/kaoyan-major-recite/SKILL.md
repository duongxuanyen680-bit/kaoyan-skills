---
name: kaoyan-major-recite
description: 通用的考研专业课主观题与辨析选择题背诵及自评复习教练（适用于材料、408、机械、经管、法硕、医学、文史等任意专业课）。围绕用户自带的本地 Markdown/JSON/文本/照片原题和参考答案，安排每日定时背诵、拆解记忆难点、登记自评反馈、用间隔重复排程并追踪薄弱点。纯本地 JSON 存储，零外部软件依赖；真题命题机制与跨年趋势研究交 major-examiner。
---

# 考研专业课背诵与复习教练

不绑定特定院校或 Notion 数据库。适用于**任意需要背诵简答、论述、计算步骤或辨析选择题的考研专业课**。原题与参考答案由用户直接提供（对话粘贴、照片截图、本地 Markdown/JSON 文件均可），本技能用纯本地 JSON 台账（`recite-store.json`）管理间隔重复排程、复习事件与答案版本。

## 内置参考与自定义资料

- 复习排程、反馈口径与薄弱点统计指南：[review-guide.md](references/review-guide.md)
- 本地 JSON 台账与接口契约：[data-contract.md](references/data-contract.md)
- 多学科记忆辅导示范（含材科基、计算机 408、经管/法学/文史）：[domain-examples.md](references/domain-examples.md)
- 扩展题库：把任意章节的题目和参考答案整理进对话或本地 `.md` 文件即可通过 `upsert` 录入本机台账；更换或更新答案版本时，台账会自动保留旧版与历史事件并重置该题排程。

## 每次任务先核对范围

1. **只求讲解或试排**：直接在对话里完成，不写入正式台账。
2. **正式录入 / 排程 / 登记反馈**：核对题目 ID、章名、题型、题干、参考答案（可选 `url` 填本地路径如 `notes/ch01.md#q1` 或留空）。题源有改动时保留旧版本，答案为空或有歧义的题标记 `待核对`，不硬排入今日计划。

## 按请求执行

- **记忆辅导**：从用户卡住的具体条件、公式量纲、因果链或法条要件入手。按需要选用因果链、对照表、反问、最小提示或口诀。用户指定的参考答案是唯一背诵口径，辅助说明与原答案分开，矛盾处请用户定口径，不擅自改原文。
- **安排复习**：默认每天 30 分钟（可在 `plan` 中用 `minutes` 调整）。用 `inspect` 查看状态，正式 `plan` 保存当日清单（同一请求沿用 `plan_id`）。按「有问题到期题 → 其他到期题 → 新题」排序，最后一题允许分段标记。
- **登记反馈**：明确提交的自评（`熟练`、`模糊`、`有问题`、`忘记`）直接登记；只说“看完了”“复习了一下”不自动升级为 `熟练`。仅在用户明确表示“其余整题已完成且无问题”时，才对同日唯一 `plan_id` 内答案版本未变且涵盖整题的未点名任务批量登记 `熟练`；半题与未反馈项保留待办。周练写回须携带 `expected_version` 核对答案版本，跨版本先展示差异并保留新版进度；不在 `plan_id` 内的题目须省略 `plan_id` 或显式标 `extra: true` 记为主动加练。同日重背保留最差自评用于短期复习；仅在明确更正前一次记录时使用 `supersedes`。
- **导出本地清单**：运行 `export-md` 可把今日计划或全库背诵索引导出为干净 Markdown，方便打印或在 Obsidian/Typora 中打开。
- **反复薄弱判断**：至少两个不同日期出现问题才标为反复薄弱；答案实质变更后保留历史事件并重新从第 1 天排程。

## 本地脚本接口

在本技能目录下运行：

```bash
python -B -X utf8 scripts/review.py [--store <台账路径>] --input <请求JSON或->
```

台账路径发现顺序（与 [data-contract.md](references/data-contract.md) 一致）：`--store <路径>` → `<KAOYAN_MAJOR_DATA_DIR>/recite-store.json` → 活动 `profile.json` 的 `paths.major_store` → 本技能下 `data/recite-store.json`（显式指定 `KAOYAN_PROFILE` 无效或缺少 `paths.major_store` 时直接报错停止，绝不回退默认库）。`inspect`、`diff` 和 `export-md` 为只读操作；正式录入与测试请用各自独立目录，测试勿触碰真实记录。

## 与其他技能交接

- **接收 `study-image-capture`**：随题带来卷别、页码、题号和原始手写图路径。判断作答只看原始手写图，转写稿只当题面用。
- **接收 `kaoyan-weekly-review` 的写回**：带写回输入文件（`op: "feedback"` 的请求 JSON）、版本基线（`expected_version`）和每条是否到期。
- **接收 `kaoyan-dashboard`**：带交接指令、题目键（`question_id`）和答案版本。答案版本与台账不同时先展示差异。
- **交给 `major-examiner`**：同一错因出现两次以上时，把这些题的题目标识（`question_id`）连同题干交过去，查共同的条件和机制。

## 无终端纯对话模式

- 当处于无本地终端或无 Python 执行环境时，跳过 `scripts/review.py`，直接依据用户提供的原题、参考答案与历史记录完成记忆拆解、无剧透背诵提问与自评整理。
- **绝不宣称已写入 `recite-store.json` 或更新排程状态**。
- 回合末尾输出可复制的待导入请求 JSON（`upsert` / `feedback` 片段）或 Markdown 复习清单，并保证提问区不提前泄露参考答案，供用户后续手动导入。
