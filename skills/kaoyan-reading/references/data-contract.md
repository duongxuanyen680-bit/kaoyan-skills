# 本地数据契约

## `data/attempts.csv`

字段：`attempt_id,year,module,unit,variant,date,time_minutes,score_actual,score_low,score_high,review_page`

- `attempt_id`：一次复盘的稳定、不含空白标识；写错误明细前先写 attempt。
- `module`：`阅读`、`完型`、`新题型`、`翻译`。
- 阅读使用 `unit=Text 1..4`；完型、新题型、翻译分别使用同名 unit。
- `variant` 仅新题型填写：`7选5`、`排序`、`小标题匹配`、`观点匹配`、`多项对应`、`小标题对应`。
- 用时与分数可留空。`score_low/score_high` 仅用于有评分依据且经用户确认的翻译建议区间。

## `data/errors.csv`

字段：`attempt_id,year,module,unit,variant,item,item_type,root_cause,detail_cause,result,issue_details,lesson,date,redo_status,review_page,error_group`

- 唯一键：`year + module + unit + variant + item`。
- `item` 为正整数：客观题题号/空号，翻译为划线句或分句序号。
- 根因：`词义`、`定位`、`句法`、`推理`、`选项比较`、`表达`。
- 客观题结果：`做错`、`蒙对`；翻译结果固定为 `失分`，且 `issue_details` 非空。
- `error_group` 只在需要表达新题型连锁错位时填写；同组逐空保存，统计按一件问题事件计算。

## JSONL 写入顺序

1. 用完整 attempts 字段运行 `python scripts/stats.py upsert-attempt --input attempts.jsonl`。
2. 用完整 errors 字段运行 `python scripts/stats.py upsert --input errors.jsonl`。
3. 运行 `python scripts/stats.py validate`。

脚本拒绝引用不存在 `attempt_id` 的错误行。测试时必须设置 `KAOYAN_READING_DATA_DIR`，不得覆盖真实数据。

## 迁移

`python scripts/stats.py migrate` 只接受旧版或当前版表头。旧版迁移前自动备份 `errors.csv`，保留历史年份、Text、题号、题型、根因、结果、教训、日期、重做状态和复盘链接；重复运行不会重复迁移。

