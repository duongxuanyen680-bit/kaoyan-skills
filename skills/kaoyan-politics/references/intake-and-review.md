# 收题、复盘卡片与本地持久化

本说明描述习题集收题规则；模拟卷照片请同时阅读 [mock-review.md](mock-review.md)。确认、证据、纯本地权威存储与幂等重试规则通用。

## 批次目录

建议在 `<KAOYAN_POLITICS_DATA_DIR>/inbox/` 下按科目和章节放置图片：

```text
inbox/科目 章节名/*.jpg
inbox/科目 章节名/YYYY-MM-DD/*.jpg
inbox/模拟题错题/年份 题源/卷次/*.jpg
```

支持科目：`马原`、`毛中特`、`新思想`、`史纲`、`思修法基`、`时政`。`毛中特` 与 `新思想` 分开编号。

无显式日期时默认使用处理当日（`Asia/Shanghai`），若属历史日期请向用户确认。批次 ID 由日期、科目、章节及排序后图片名+哈希前 8 位组成，不以文件修改时间作为证据。

## 证据门禁

每道拟入库题目必须具备：
- 完整可读题干与全部选项；
- 题型（`单选` 或 `多选`）、题号及所属章节/卷次；
- 用户本人答案；
- 可见答案依据或用户明确提供的正确答案。

模糊文字标 `识别不确定` 并暂缓该题。

## 紧凑复盘卡

- 题目标识：资料版本 | 题源 | 科目 | 章节（或卷次） | 题型 | 题号
- 对应章节/复习单元（如已定位）
- 暂定具体考点（基于题面证据，不从章节映射机械复制）
- 暂定根因 + 观察证据
- 作答表现
- 正确识别信号
- 一句话教训
- 背诵依据与权威信源核验（对照用户提供的讲义/笔记；未涵盖表述核验官方权威来源并附出处）

## JSONL 入库字段（`upsert`）

必填字段：`batch_id`、`source_version`、`source`、`subject`、`source_chapter`、`qtype`、`question_no`、`mapped_unit`、`confirmed_concept`、`root_cause`、`performance`、`my_answer`、`correct_answer`、`lesson`、`seen_date`、`attempt_type`（`initial` / `redo`）、`evidence_paths`、`confirmed: true`。`redo` 时另填 `redo_status`（`重做已对` / `重做仍错`）。

模拟卷另需：`source_kind: "模拟题"`、`paper_no`、`question_text`、`analysis`（时政题另填 `event_context`）。

脚本自动生成稳定的 `question_id` 与 `attempt_id`，重复提交同一批次/题目/作答类型会幂等跳过。全部题目解决并本地保存后，才可按授权归档原始冻结照片。
