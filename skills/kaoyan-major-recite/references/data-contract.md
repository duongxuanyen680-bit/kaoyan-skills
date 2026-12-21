# 本地数据契约（`recite-store.json`）

`scripts/review.py` 仅使用 Python 标准库，管理单一本地 JSON 台账。默认路径为 `<KAOYAN_MAJOR_DATA_DIR>/recite-store.json`（未设置时默认本技能 `data/recite-store.json`），也可用 `--store <路径>` 显式指定。

## 核心操作（JSON `op` 字段）

| `op` | 只读 | 说明 |
| --- | --- | --- |
| `bind` | 否 | 可选配置 `intervals`（正整数递增数组，默认 `[1, 3, 7, 14, 30]`）及任意自定义 `binding` 元信息 |
| `upsert` | 否 | 录入或更新题目列表（`questions`）；实质修改 `question`/`answer` 会递增 `version` 并存档旧版；仅空白差异可标 `format_only: true` |
| `inspect` | 是 | 查询题库总数，或传入 `ids` 读取指定题目汇总（加 `include_source: true` 返回题干与答案） |
| `plan` | 否 | 按 `minutes`（默认 30）和 `date` 生成并保存今日背诵计划（同 `plan_id` 幂等） |
| `feedback` | 否 | 登记自评事件（`熟练` / `模糊` / `有问题` / `忘记`），支持 `rest_completed`、`supersedes` 与 `batch_id` 幂等防重 |
| `export-md` | 是 | 输出今日计划或全库背诵状态的 Markdown 文本（`scope: "today" | "index"`） |
| `diff` / `ack` | `diff` 只读 | 可选增量同步快照接口（供用户自建外部插件对接，默认纯本地工作流无需调用） |

## 题目必填字段（`upsert`）

- 新题需提供：`source_page`（章名/来源文件标识）、`source_key`（题号或稳定锚点）、`title`、`chapter`、`kind`（`选择题` / `简答/论述` / `计算` / `作图` / `其他`）、`question`。
- 可选字段：`url`（可填本地路径如 `notes/ch01.md#q1` 或外部链接，也可留空）、`answer`（为空时自动置为 `待核对`）、`wrong_choices`、`tags`、`minutes`（默认选择 2 分钟，其余 5 分钟）、`task`、`hint`、`aid`、`suspected`、`state`。
- 自动生成稳定 ID：`ITEM-<sha256(source_page, source_key)[:16]>`（兼容已有自定义 ID）。

## 原子写入与恢复

每次写操作前先加 `.lock` 文件，写入同目录临时文件并 `fsync`，备份旧文件为 `.bak` 后原子 `os.replace`。任意校验失败均不改动已提交的台账。
