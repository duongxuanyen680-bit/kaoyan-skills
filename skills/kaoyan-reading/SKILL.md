---
name: kaoyan-reading
description: 考研英语（英语一 / 英语二）阅读、完形（完型）、新题型和翻译的个人作答复盘、错因确认、重做统计与本地 CSV 存储。零外部软件依赖，支持自备真题/译文讲义扩展。单纯命题分析交 english-examiner，作文批改交 kaoyan-writing。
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
5. 只将用户明确标出的难词连同原句移交 `kaoyan-vocab`，不直接改词库或导入全文词汇。

## 保存、重做与统计

在本技能目录运行 `python -X utf8 scripts/stats.py`。默认数据目录为本技能 `data/`（含 `attempts.csv` 与 `errors.csv`），建议通过环境变量 `KAOYAN_READING_DATA_DIR` 指向用户的独立学习目录。

- 确认保存后按 [数据契约](references/data-contract.md) 先 `upsert-attempt` 再批量 `upsert`，最后 `validate` 并回读。全对且有把握只写 attempt（可选同时在 `data/reviews/` 保存复盘 Markdown）。同次补充或重试沿用 `attempt_id`。
- 更新已确认的重做状态：`update-redo --year 2010 --module 完型 --unit 完型 --item 3 --status 重做已对`（新题型另给 `--variant`）。
- 统计查询：`compare --count N`、`stats [--week]`、`worst --top N`、`trend`（均可加 `--module 模块`）。报告样本数与分母，区分尝试、明细和问题事件。
- 首次设置时运行 `init`。测试请将 `KAOYAN_READING_DATA_DIR` 指向隔离临时目录。
- 用户可自带任意真题文本或翻译讲义目录供复盘参考，无需依赖任何固定讲义文件。
