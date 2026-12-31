---
name: kaoyan-reading
description: 考研英语（英语一 / 英语二）阅读、完形（完型）、新题型和翻译的个人作答复盘、错因确认、重做统计与本地 CSV 存储。零外部软件依赖，支持自备真题/译文讲义扩展。单纯命题分析交 english-examiner，作文批改交 kaoyan-writing，难词制卡与辨认复习交 kaoyan-vocab。
---

# 考研英语阅读与翻译复盘

纯本地存储（`attempts.csv` 与 `errors.csv`），不依赖 Notion 或任何外部笔记软件。围绕用户实际作答找出最早偏差，给出下次能用的判断动作。同时支持英语一（201）与英语二（204）。

只问解法、只试批或只统计时在对话中完成。请求记录时，先展示具体暂定诊断，经用户确认或修正后再写入 CSV。

## 复盘与证据

1. 用用户提供的原文、题图、卷面或文字核对年份、模块、单元、题号及答案映射。看图先区分印刷答案、原选、改选和批注，不把识别猜测当作答。
2. 读 [错因表](references/cause-dictionary.md)、[复盘页模板](references/review-template.md) 及对应模块说明：
   - [阅读](references/modules/reading.md)：定位句、题干改写与最接近干扰项对照，指出范围或态度在哪个词上变化。
   - [完型](references/modules/cloze.md)：候选项放回句中，比较搭配、句法位置与上下文逻辑。
   - [新题型](references/modules/new-question.md)：检查指代与衔接链（支持 `7选5`、`排序`、`小标题匹配`、`观点匹配`、`多项对应`、`小标题对应`）。连续错位逐空保留，共用 `error_group`。
   - [翻译](references/modules/translation.md)：按意群比对修饰、否定与限定词，接受等义表达。多个失分点放 `issue_details`，有明确评分依据才给建议区间。
3. 先说明原文怎样支持答案，再对照用户当时的思路。缺答案、译文、思路或原文时，完成有把握部分并集中询问缺口。不凭选项反推个人根因。
4. 客观题仅记录做错、蒙对项，翻译仅记确有问题的句段。每项给证据、用户路径、正确路径、一个暂定最早根因及细因、问题明细和一句话教训。
5. 若同时安装了 `kaoyan-vocab`，仅将用户明确标出的难词连同原句移交 `kaoyan-vocab`；单独使用本技能时直接列出待背难词与原句义，不代改外部词库。

## 保存、重做与统计

在本技能目录运行 `python -B scripts/stats.py`。存储目录发现顺序：`KAOYAN_READING_DATA_DIR` → 活动 `profile.json` 的 `paths.reading_dir` → 本技能 `data/`。

- 确认保存后按 [数据契约](references/data-contract.md) 先 `upsert-attempt` 再批量 `upsert`（每条含 `exam`: `en1` / `en2` / `待确认`），最后 `validate` 并回读。全对且有把握只写 attempt。同次补充或重试沿用 `attempt_id`。
- 更新已确认的重做状态：`update-redo --exam en1 --year 2010 --module 完型 --unit 完型 --item 3 --status 重做已对`（新题型另给 `--variant`；省略 `--exam` 若命中多卷同题会报错拒绝）。
- 统计查询：`compare --count N`、`stats [--week]`、`worst --top N`、`trend`（均可加 `--module 模块` 与 `--exam en1|en2|待确认`）。报告样本数与分母，区分尝试、明细和问题事件。
- 首次设置时运行 `init`；从旧表升级运行 `migrate`（自动备份并补齐 `exam=待确认`）。测试请将 `KAOYAN_READING_DATA_DIR` 指向隔离临时目录。
- 用户可自带任意真题文本或翻译讲义目录供复盘参考，无需依赖任何固定讲义文件。

## 与其他技能交接

- **接收 `study-image-capture`**：随题带来卷别、页码、题号和原始手写图路径。判断作答只看原始手写图，转写稿只当题面用。
- **接收 `kaoyan-weekly-review` 的写回**：带写回输入文件（新错题的 `upsert` 输入，或 `update-redo` 的完整参数）、版本基线（当前 `redo_status`）和每条是否到期。
- **接收 `kaoyan-dashboard`**：带交接指令和题目键（卷别、年份、模块、单元、题号）。新题型先从台账补上 `variant`。
- **交给 `english-examiner`**：同一错因出现两次以上时，把这些题的题目标识（`exam/year/module/unit/variant/item`）交过去，查共同的设问或干扰机制。错因仍由本技能和用户确认。

## 无终端纯对话模式

- 当处于无本地终端或无 Python 执行环境时，跳过 `scripts/stats.py`，直接依据用户提供的原文、题干与作答完成错因复盘与长难句精译。
- **绝不宣称已写入 `attempts.csv`、`errors.csv` 或已更新重做状态**。
- 确认诊断后，在回复末尾输出可复制的待导入 CSV / JSONL 行与 Markdown 复盘摘要，供用户后续手动导入本地目录。
