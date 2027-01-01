# 本地数据契约（`recite-store.json`）

`scripts/review.py` 仅使用 Python 标准库，管理单一本地 JSON 台账。存储路径发现顺序：`--store <路径>` → `<KAOYAN_MAJOR_DATA_DIR>/recite-store.json` → 活动 `profile.json` 的 `paths.major_store` → `<skill-root>/data/recite-store.json`。

- **只读命令（`inspect` / `diff` / `export-md`）**在父目录或台账文件不存在时安全返回空状态（`count: 0`），不创建目录或文件。
- **写操作**自动创建缺失父目录并加 `.lock` 原子落盘。
- 默认 `intervals` 和 `plan` 的 `minutes` 会优先读取活动 `profile.json` 的 `defaults.major_intervals` 与 `defaults.major_daily_minutes`。
- 级别和下次日期不落盘，每次读取时按全部事件重算；规则见 [review-guide.md](review-guide.md)。看板用同一条规则重算，改动时两处要一起改。

## 核心操作（JSON `op` 字段）

| `op` | 只读 | 说明 |
| --- | --- | --- |
| `bind` | 否 | 可选配置 `intervals`（正整数递增数组，默认 `[1, 3, 7, 14, 30]`）及任意自定义 `binding` 元信息 |
| `upsert` | 否 | 录入或更新题目列表（`questions`）；实质修改 `question`/`answer` 需显式传 `id` 或 `revise: true`（否则拒绝以防跨年冲突静默覆盖）；仅空白差异可标 `format_only: true` |
| `inspect` | 是 | 查询题库总数，或传入 `ids` 读取指定题目汇总（加 `include_source: true` 返回题干与答案） |
| `plan` | 否 | 按 `minutes` 和 `date` 生成并保存今日背诵计划（同 `plan_id` 幂等） |
| `feedback` | 否 | 登记自评事件（`熟练` / `模糊` / `有问题` / `忘记`），支持 `rest_completed`、`supersedes`、`batch_id` 幂等防重，每条可带 `expected_version` 校验答案版本；传 `plan_id` 时计划外题目需显式标 `extra: true`（记为 `source: "extra"`，保留计划内任务待办） |
| `export-md` | 是 | 输出今日计划或全库背诵状态的 Markdown 文本（`scope: "today" | "index"`） |
| `diff` / `ack` | `diff` 只读 | 可选增量同步快照接口（供用户自建外部插件对接，默认纯本地工作流无需调用） |

## 题目字段（`upsert`）

- 必填：`source_page`（科目/章名/来源文件标识）、`source_key`（题号或锚点）、`title`、`chapter`（标签）、`kind`（`选择题` / `简答/论述` / `计算` / `作图` / `其他`）、`question`。
- 推荐结构化定位字段（防跨年/跨卷冲突）：`exam_code`（如 `408`、`827`）、`source`（真题/教材名）、`year`（年份）、`paper`（卷号/套号）、`question_no`、`subquestion`。
- 可选字段：`url`（本地路径或外部链接）、`answer`（为空时自动置为 `待核对`）、`wrong_choices`、`tags`、`minutes`（默认选择 2 分钟，其余 5 分钟）、`task`、`hint`、`aid`、`suspected`、`state`、`revise`、`format_only`。
- 稳定 ID：未传结构化字段时为 `ITEM-<sha256(source_page, source_key)[:16]>`；传任一结构化字段时基于完整 8 元锚点生成，保证跨年同题号（如 2024 vs 2025 408 第 1 题）互不覆盖。

## 原子写入与恢复

每次写操作前先加 `.lock` 文件，写入同目录临时文件并 `fsync`，备份旧文件为 `.bak` 后原子 `os.replace`。任意校验失败均不改动已提交的台账。
