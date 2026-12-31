---
name: kaoyan-politics
description: 复盘考研政治选择题（单选、多选），支持任意习题集（如肖1000、腿姐、徐涛等）及模拟卷（肖八、肖四等）的拍照错题、蒙对、犹豫、重练和薄弱点查询。纯本地 CSV + Markdown 存储，零外部软件依赖，支持自带背诵讲义与章节映射表扩展。主观分析题交 kaoyan-politics-essay，命题研究交 politics-examiner。
---

# 考研政治选择题复盘

纯本地管理 `questions.csv`、`attempts.csv` 与导出的错题总结 `summary.md`，不依赖 Notion 或任何外部软件。支持任意备考年份、任意习题集与模拟卷。

按用户意图区分讲题、查历史、复盘入库与导出总结。只讲题时直接在对话里解释选项，缺个人作答或答案页时标明哪些属于独立判断，不写 CSV、不移动照片。

## 本地目录与扩展参考

- 存储根目录发现顺序：`KAOYAN_POLITICS_DATA_DIR` → 活动 `profile.json` 的 `paths.politics_dir` → `<skill>/data`；CSV 与派生总结位于根目录下的 `data/` 子目录（即 `<politics_dir>/data/{questions.csv, attempts.csv, summary.md, chapter-map.csv}`，单技能独立兜底时为 `<skill>/data/data/`）。
- 单技能独立安装时同样完整支持选择题入库、重做与统计；若需主观分析题模板辅导可按需安装 `kaoyan-politics-essay`。
- 所有命令在本技能目录运行：`python -B -X utf8 scripts/politics.py <命令>`。
- **可选章节映射**：若用户有自用习题集与讲义的对应表，可参照 [chapter-source.example.csv](references/chapter-source.example.csv) 填写 `chapter-source.csv` 与 `config.json` 后运行 `build-map [--source <chapter-source.csv>]` 和 `lookup --subject <科目> --chapter <章节> --qtype 单选|多选 --number <题号> [--format table|json]`；**不配置映射表也可正常入库、统计、重练与导出总结**。
- **参考讲义**：复盘时可直接附上用户自己的背诵手册/讲义摘录，未涵盖的政策讲话与时政表述须注明需核对当年权威官方原文（如 `gov.cn`、`news.cn`、`qstheory.cn`、`12371.cn`）。

## 收题与证据

复盘批次先读 [intake-and-review.md](references/intake-and-review.md)；模拟卷再读 [mock-review.md](references/mock-review.md)；自建映射表读 [mapping-contract.md](references/mapping-contract.md)。

- **习题集**：放 `inbox/科目 章节名/`（日期子目录可选），记录原书版本、习题集名称、科目、章节、题型与题号。
- **模拟卷**：放 `inbox/模拟题错题/年份 题源/卷次/`，用 `freeze-mock` 冻结原文件名、哈希与清单，按完整卷题身份隔离跨卷记录，保留原卷题号。

先拼合跨图题面，区分用户答案、批改记号与标准答案。入库须有完整可辨题面、本人作答与可见答案依据（或用户明确提供答案）。争议或模糊题暂缓入库并集中列出缺口。

## 讲清为什么

1. **定位依据**：对照用户提供的讲义/背诵笔记（如有）给出章名、小节与原句/近句；无本地讲义时直接依据权威教材表述解释，纯时政专题标为 `教材外时政专题 · 具体事件`。
2. **辨析选项**：核对设问的主体、时间、范围与条件，说明为什么支持或排除每个争议选项。时政题须注明事件名称、时间、主体、考查关联与核验来源。
3. **核对个人错因**：按 [cause-model.md](references/cause-model.md) 区分答案差异、考点与个人解释。蒙对、犹豫后对如实记录；重做确定做对时本次根因和教训留空，旧诊断保留。
4. **整批确认**：集中展示每题身份、双方答案、依据、考点、错因、表现、识别信号和一句话教训。取得用户明确确认后才执行写入。

## 保存、总结与归档

1. 生成已确认 JSONL，运行 `upsert --input <文件>` 与 `validate --scope data` 并回读。同批次、题目及作答类型重试幂等跳过。
2. 运行 `export-summary [--output <Markdown路径>]`（默认写入 `<politics_dir>/data/summary.md`），自动按科目汇集「模拟题首次及重做出错」与「习题集重做仍错」的一句话教训（做对题含蒙对/犹豫后对不收录）。
3. 整批全部解决并本地保存后，才按授权归档冻结照片（模拟卷用 `archive-mock --input <清单>`）。

## 查询与维护

- `stats [--week]`、`weak --by concept|mapped-unit|root-cause|performance --top N`、`confusions`、`redo-list --top N`。
- 更新已确认重做状态：`update-redo --question-id <ID> --status 重做已对|重做仍错 [--date YYYY-MM-DD]`。
- 首次使用运行 `init`；从旧表升级模拟卷字段运行 `migrate-mock`（自动备份并兼容扩展旧表头）；日常检查用 `validate --scope data`。
- 测试请把 `KAOYAN_POLITICS_DATA_DIR` 指向隔离临时目录。

## 与其他技能交接

- **接收 `study-image-capture`**：随题带来卷别、页码、题号和原始手写图路径。判断作答只看原始手写图，转写稿只当题面用。
- **接收 `kaoyan-weekly-review` 的写回**：带写回输入文件（`upsert` 的 JSONL）、版本基线（当前 `redo_status`）和每条是否到期。
- **接收 `kaoyan-dashboard`**：带交接指令和题目键（`question_id`）。
- **交给 `politics-examiner`**：同一错因出现两次以上时，把这些题的题目标识（`question_id`）交过去，查共同的概念边界。错因仍由本技能和用户确认。

## 无终端纯对话模式

- 当处于无本地终端或无 Python 执行环境时，跳过 `scripts/politics.py` 命令与照片归档，直接按上述流程完成选项辨析、依据定位与错因确认。
- **绝不宣称已写入本地 CSV、更新重做状态或归档照片**。
- 确认完成后，在回复末尾输出可复制的待导入记录（标准 JSONL 行或 Markdown 错题教训条），供用户后续手动导入本地台账。
