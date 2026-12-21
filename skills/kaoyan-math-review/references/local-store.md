# 纯本地数学错题库（`local_store.py`）

默认目录为 `<KAOYAN_MATH_DATA_DIR>`（未设置时默认本技能 `data/`），也可在调用脚本时传 `--store-dir <路径>`。所有文本文件统一使用 BOM-free UTF-8。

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
    ├── 错题/<normalized-key>.md     # 每道错题的复盘历史与深讲
    ├── 报告/<report-id>.md          # 年份或模拟卷归纳报告
    └── 来源页/<source-id>.md        # 可选题干原文快照
```

## 唯一标识与三张表

- `数学错题复盘记录`：习题集（660、880、严选题等）错题。
- `数学真题错题复盘记录`：历年统考真题错题。
- `数学模拟卷错题复盘记录`：模拟卷错题。
- 题目标识：`source_id|normalized_question_label`（如 `2024-math2|第10题`）。将 `|` 替换为 `~` 并去掉非法文件名字符即为 `正文/错题/` 下的文件名。

## 常用命令

```bash
# 保存或合并行（输入为 JSON 数组或 {"results": [...]}）
python -X utf8 scripts/local_store.py --table 数学错题复盘记录=rows.json --store-dir <目录>

# 检查每行是否都有对应正文和报告
python -X utf8 scripts/local_store.py --check --store-dir <目录>

# 记录整卷估分（加 --real 表示实际得分）
python -X utf8 scripts/local_store.py --score 2024 118 126 2026-10-11 --basis "选填 70/80，解答 48-56/70" --store-dir <目录>
```

写入后脚本自动重建对应 CSV、`记录快照.json`、`索引.md` 与 `manifest.json`。
