# 可选章节映射契约

章节映射完全可选：未配置映射表时，`kaoyan-politics` 仍可正常执行 `init`、`upsert`、`stats`、`weak`、`redo-list`、`export-summary` 和模拟卷归档。

## 何时使用

当你同时使用一本习题集和另一套背诵讲义（例如不同老师的章次划分不同），希望输入习题集章号和题号就自动给出讲义复习单元候选时，可启用本机制：

1. 将自用对应关系表整理为 [chapter-source.example.csv](chapter-source.example.csv) 所示的 CSV 列（`subject,mapped_chapter,mapped_unit,single_numbers,multiple_numbers,source_file,source_page,source_row,source_note`），保存为 `data/chapter-source.csv`。
2. 在 `config.json` 中填写 `mapping_pdf_dir`、`mapping_source_csv`、`mapping_pdf_files`、`mapping_subjects` 和 `mapping_expected_coverage`。
3. 运行：

```bash
python -B -X utf8 scripts/politics.py build-map [--source <chapter-source.csv>]
python -B -X utf8 scripts/politics.py lookup --subject 马原 --chapter 导论 --qtype 单选 --number 3 [--format table|json]
```

## 约束与边界

- 映射表只提供「章节/复习单元候选」，不能直接作为该题的具体考点 `confirmed_concept`。
- `chapter-map.csv` 由脚本派生生成，勿手工编辑。
- 若存在跨章脚注映射，保留全部候选并交用户确认。
