# 本地数据契约

存储目录发现顺序：`KAOYAN_READING_DATA_DIR` → 活动 `profile.json` 的 `paths.reading_dir` → `<skill-root>/data`。

## `attempts.csv`

字段：`attempt_id,exam,year,module,unit,variant,date,time_minutes,score_actual,score_low,score_high,review_page`

- `attempt_id`：一次复盘的稳定、不含空白标识；写错误明细前先写 attempt。
- `exam`：`en1`（英语一）、`en2`（英语二）或 `待确认`（兼容旧表迁移及未标卷种输入）。
- `module`：`阅读`、`完型`、`新题型`、`翻译`。
- 阅读使用 `unit=Text 1..4`；完型、新题型、翻译分别使用同名 unit。
- `variant` 仅新题型填写：`7选5`、`排序`、`小标题匹配`、`观点匹配`、`多项对应`、`小标题对应`。
- 用时与分数可留空。`score_low/score_high` 仅用于有评分依据且经用户确认的翻译建议区间。

## `errors.csv`

字段：`attempt_id,exam,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group`

- 唯一键：`exam + year + module + unit + variant + item`（保证同一年份英语一与英语二同题号互不覆盖）。
- `item` 为正整数：客观题题号/空号，翻译为划线句或分句序号。
- 根因：`词义`、`定位`、`句法`、`推理`、`选项比较`、`表达`。
- 客观题结果：`做错`、`蒙对`；翻译结果固定为 `失分`，且 `issue_details` 非空。
- `error_group` 只在需要表达新题型连锁错位时填写；同组逐空保存，统计按一件问题事件计算。
- `update-redo` 支持 `--exam en1|en2|待确认`；省略时若命中多卷同题会报错拒绝静默更新。

## JSONL 写入顺序

1. 用完整 attempts 字段运行 `python -B scripts/stats.py upsert-attempt --input attempts.jsonl`。
2. 用完整 errors 字段运行 `python -B scripts/stats.py upsert --input errors.jsonl`。
3. 运行 `python -B scripts/stats.py validate`。

脚本拒绝引用不存在 `attempt_id` 或 `exam` 与对应 `attempt` 不一致的错误行。测试时必须设置 `KAOYAN_READING_DATA_DIR`，不得覆盖真实数据。

## 迁移

`python -B scripts/stats.py migrate` 幂等支持从旧版 10 列阅读 CSV 或上一版缺 `exam` 列的通用 CSV 自动备份并补齐 `exam=待确认`；重复运行不会重复迁移。
