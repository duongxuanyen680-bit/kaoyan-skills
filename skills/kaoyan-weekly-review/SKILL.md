---
name: kaoyan-weekly-review
description: 从本地各科复盘库（数学、英语难词与阅读/完形/新题型/翻译、政治、专业课）自动按优先级与 14 天冷却规则抽题，生成独立的纯本地 Markdown 周复盘练习页与答案隔离清单，并支持批改后回写指导。科目可插拔、配额可配置，零外部软件依赖。
---

# 考研跨科周复盘生成器

纯本地读取各姊妹技能的数据目录，生成可打印的 Markdown 周练试卷（`weekly-review-YYYY-MM-DD.md`）与防重清单（`manifest-YYYY-MM-DD.json`）。不依赖 Notion 或任何外部服务，也不绑定固定科目组合：只启用了 2 科或部分库尚未录入时，脚本自动跳过缺失科目并为可用科目出卷。

## 快速命令

在本技能目录下运行：

```bash
# 1. 只读检查各科可用候选数
python -X utf8 scripts/weekly_review.py inspect-local --config <workspace.json>

# 2. 预览抽题计划（不落盘练习页）
python -X utf8 scripts/weekly_review.py plan --config <workspace.json>

# 3. 生成周练 Markdown + manifest JSON
python -X utf8 scripts/weekly_review.py build --config <workspace.json> --output-dir <输出目录>

# 4. 校验答案隔离与数量一致
python -X utf8 scripts/weekly_review.py validate --manifest <manifest.json> --page <weekly-review.md>

# 5. 隔离自测
python -X utf8 scripts/weekly_review.py self-test
```

支持通过 `config/workspace.json`、环境变量（`KAOYAN_MATH_DATA_DIR`、`KAOYAN_VOCAB_DATA_DIR`、`KAOYAN_READING_DATA_DIR`、`KAOYAN_POLITICS_DATA_DIR`、`KAOYAN_MAJOR_DATA_DIR`）或 CLI 参数传入路径与配额（`--quotas`）。

## 选题与答案隔离规则

- 详见 [题源与选择规则](references/source-contract.md) 与 [页面与校验规则](references/page-contract.md)。
- 默认配额：高数 5、线代 5、难词 20、阅读单元 1、政治 10、专业课 1。可用 `--quotas` 或 `workspace.json` 自由调整。
- 扫描输出目录下近 `cooldown_days` 天（默认 14 天）的 `manifest-*.json`，自动跳过近期已出过的题目，避免短期重复刷题。
- **严格答案隔离**：题面区在 `## 参考答案与历史诊断（作答后再核对）` 分隔线之前，自动剥离数学错题正文中的答案/诊断/错因段落；`validate` 会阻止任何答案泄露。

## 批改与确认后写回

- 批改阶段只批用户实际提交的作答，不改动原周练文件。
- 需要把周练结果写回各科库时，按 [分科写回契约](references/writeback-contract.md) 展示精确变更预览，**取得用户明确确认后**再调用各姊妹技能自己的本地脚本执行（数学 `local_store.py`、词汇 `review.py`、阅读 `stats.py`、政治 `politics.py`、专业课 `review.py`），绝不直接手改原始 CSV/JSON。
