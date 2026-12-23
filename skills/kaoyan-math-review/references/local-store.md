# 纯本地数学错题库（`local_store.py`）

默认目录发现顺序：`--store-dir` → `KAOYAN_MATH_DATA_DIR` → 活动 `profile.json` 的 `paths.math_dir` → 本技能 `data/`。所有文本文件统一使用 BOM-free UTF-8。

## 目录结构

```text
<math-data-dir>/
├── 数学错题复盘记录.csv
├── 数学真题错题复盘记录.csv
├── 数学模拟卷错题复盘记录.csv
├── 真题估分.csv
├── 记录快照.json
├── 索引.md
├── manifest.json
└── 正文/
    ├── 错题/<normalized-key>__<hash8>.md   # 复盘历史与深讲（哈希防撞）
    ├── 题干/<normalized-key>__<hash8>.md   # 独立纯题干（不含解答/诊断）
    ├── 报告/<report-id>__<hash8>.md        # 年份或模拟卷归纳报告
    └── 来源页/<source-id>.md               # 可选来源页快照
```

## 唯一标识与三张表

- `数学错题复盘记录`：习题集（660、880、严选题等）错题。
- `数学真题错题复盘记录`：历年统考真题错题。
- `数学模拟卷错题复盘记录`：模拟卷错题。
- 题目标识：`source_id|normalized_question_label`（如 `2024-math2|第10题`）。同一 `source_id` 下若同时有数学一、数学二同号题，请为不同卷种使用不同的 `source_id`。将 `|` 替换为 `~`、清理非法字符后拼接 `sha256(ident)[:8]` 即为 `正文/错题/` 与 `正文/题干/` 下的实际文件名（兼容读取无碰撞的旧文件名）。

## 推荐写入流程（`--manifest`）

日常复盘、二刷、更正、跨卷迁移和报告归纳统一走清单事务，避免覆盖或并发冲突：

```bash
# 1. 导出当前本地快照
python -B scripts/local_store.py --export-live live.json --store-dir <目录>

# 2. 用 review_bundle.py 校验并生成 manifest.json 与预览
python -B scripts/review_bundle.py gate bundle.json
python -B scripts/review_bundle.py manifest --bundle bundle.json --live live.json --output write-manifest.json
python -B scripts/review_bundle.py preview --manifest write-manifest.json

# 3. 用户确认后原子落盘（带写锁、.manifest-pending.json 恢复日志与落盘自检）
python -B scripts/local_store.py --manifest write-manifest.json --store-dir <目录>
```

## 表格导入与自检（`--table` / `--check`）

`--table` 仅适用于初次批量导入或非回退合并；默认共用写锁并拒绝与 `.manifest-pending.json` 并发。遇到复盘次数倒退、最近复盘日期倒退或明确卷种冲突时，会整批拒绝（退出码 2）并保持原文件不变。只有明确要做人工迁移或回滚时才传 `--allow-regression` 或 `--replace`。

```bash
# 初次导入或非回退合并（输入为 JSON 数组或 {"results": [...]}）
python -B scripts/local_store.py --table 数学错题复盘记录=rows.json --store-dir <目录>

# 检查快照/CSV/manifest 哈希、未完成事务、空正文、题干一致性和报告断链
python -B scripts/local_store.py --check --store-dir <目录>

# 记录整卷估分（加 --real 表示实际得分）
python -B scripts/local_store.py --score 2024 118 126 2026-10-11 --exam 数学二 --basis "选填 70/80，解答 48-56/70" --store-dir <目录>
```

写入后脚本自动重建对应 CSV、`记录快照.json`、`索引.md` 与 `manifest.json`。
