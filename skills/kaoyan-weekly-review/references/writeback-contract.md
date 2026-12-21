# 分科批改与写回契约

`kaoyan-weekly-review` 本身只读读取各科库，**不直接改写任何科目的 CSV 或 JSON**。

完成周练批改后，按用户实际提交的作答列出拟写回清单（科目、题目标识、原状态、拟更新状态、本次证据），**取得用户明确确认后**，分别调用对应姊妹技能的脚本执行：

| 科目 | 目标脚本 | 写回方式 |
| --- | --- | --- |
| 数学 | `kaoyan-math-review/scripts/review_bundle.py` + `local_store.py` | 经 `gate/manifest/preview` 校验后写入新尝试并更新掌握等级 |
| 英语难词 | `kaoyan-vocab/scripts/review.py` | 使用 `grade-batch --input <batch.jsonl>` 按实际首轮表现记分 |
| 英语阅读/翻译 | `kaoyan-reading/scripts/stats.py` | 使用 `update-redo` 更新对应重做状态（新错题另建 attempt/error） |
| 政治选择题 | `kaoyan-politics/scripts/politics.py` | 模拟卷走完整 `upsert` (`attempt_type=redo`)，习题集可走 `upsert` 或 `update-redo`，之后运行 `export-summary` |
| 专业课背诵 | `kaoyan-major-recite/scripts/review.py` | 使用 `op: "feedback"` 提交自评与问题卡点 |

未提交或证据不足的条目保持原状，不替用户补填状态。
