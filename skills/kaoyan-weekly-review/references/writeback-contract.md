# 分科批改与写回契约

`kaoyan-weekly-review` 本身只读读取各科库，**不直接改写任何科目的 CSV 或 JSON**。

完成周练批改后，按用户实际提交的作答一次列明拟写回清单（目标库路径、题号/稳定标识、变更前后、本次证据与版本基线），**取得用户明确确认后**，只写用户确认的条目（例如用户只确认第 2 题就只写第 2 题），分别调用对应姊妹技能的脚本执行，完成后回读并报告成功、跳过、失败各几项：

| 科目 | 目标脚本 | 写回方式 |
| --- | --- | --- |
| 数学 | `kaoyan-math-review/scripts/review_bundle.py` + `local_store.py` | 用 `local_store.py --export-live live.json` 导出基线，经 `gate/manifest/preview` 校验后 `--manifest` 原子并发检查落盘 |
| 英语难词 | `kaoyan-vocab/scripts/review.py` | 使用 `grade-batch --input <batch.jsonl>` 按实际首轮表现记分 |
| 英语阅读/翻译 | `kaoyan-reading/scripts/stats.py` | 使用 `update-redo`（多卷同题必传 `--exam`）更新对应重做状态（新错题另建 attempt/error） |
| 政治选择题 | `kaoyan-politics/scripts/politics.py` | 模拟卷及需要入总结的习题集重做走完整 `upsert`（`attempt_type=redo`，含本次作答证据与教训），之后运行 `export-summary`；仅用 `update-redo` 改习题集状态不会进入 `summary.md` |
| 专业课背诵 | `kaoyan-major-recite/scripts/review.py` | 使用 `op: "feedback"` 提交自评与问题卡点，每条携带 `manifest` 中的 `answer_version` 作为 `expected_version` 与 `source: "weekly_review"`；若版本已变则先展示差异并保留新版进度 |

每次交接都带三样，缺一样就先补齐再请用户确认：

- **写回输入文件**：上表脚本要读的文件。`update-redo` 不读文件，改为列出完整命令参数。
- **版本基线**：出卷后该条在台账里的当前状态。数学用导出的 `live.json`，难词用掌握度和下次复习日期，阅读和政治用当前重做状态，专业课用 `answer_version`。写入前再读一次台账，与基线不一致的条目先给用户看差异。
- **是否到期**：逐条写明到期、未到期，或“无到期日”（该科台账没有到期日字段）。

未提交、只要求“只看/别存”或证据不足的条目保持原状，不替用户补填状态。
