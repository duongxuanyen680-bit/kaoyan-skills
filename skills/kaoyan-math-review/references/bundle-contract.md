# 批次和确定性校验

只在需要保存时构建 UTF-8 JSON 临时批次。主智能体先核对证据及数学；脚本检查数据和操作不变式，不负责推理。旧协议中间文件不能直接续写，须从原材料与本地快照重建 v3。

## 命令
以下路径相对本技能目录，实际运行将所有 JSON 与预览文件参数换成隔离临时目录下的路径。
```text
python -B -X utf8 scripts/local_store.py --export-live live.json [--keys "标识1,标识2"] [--summary-ids "报告ID"]
python -B -X utf8 scripts/review_bundle.py gate batch.json
python -B -X utf8 scripts/review_bundle.py manifest --bundle batch.json --live live.json --output manifest.json
python -B -X utf8 scripts/review_bundle.py preview --manifest manifest.json --output preview.md
python -B -X utf8 scripts/local_store.py --manifest manifest.json [--target-table 数学真题错题复盘记录]
python -B -X utf8 scripts/review_bundle.py reconcile --manifest manifest.json --actual actual.json
python -B -X utf8 scripts/review_bundle.py self-test
```
validate 是 gate 的别名。`local_store.py --manifest` 会加 `.store.lock` 文件锁并在写入前整批核对每项目标：与 `expected` 一致视为已应用幂等跳过，与 `before` 一致才允许写入，其余情况报冲突并保持全库原状不回退。`reconcile` 非零退出意味着未完成或冲突，不可报告保存成功。

## 纯本地完整闭环示例

1. **空库首次录入**：先用 `local_store.py --export-live live.json --keys "练习册|第1题"` 生成空基线（`rows["练习册|第1题"] == []`），编写 `batch.json`（`event="new"`，`prior_attempts=[]`，`write=true`），依次执行 `gate` → `manifest` → `preview`。
2. **确认保存与重启回读**：向用户展示 `preview.md`，取得明确确认后执行 `local_store.py --manifest manifest.json`。脚本写入哈希防撞文件名（`正文/错题/<规范名>__<hash8>.md` 与 `正文/题干/<规范名>__<hash8>.md`）、三张 CSV、`记录快照.json` 与 `索引.md`，并执行磁盘回读与 `--check`。重新打开会话后，再次运行 `local_store.py --check` 或 `--export-live` 即可完整恢复状态。
3. **第二次复盘**：运行 `local_store.py --export-live live-d2.json --keys "练习册|第1题"`（自动把 `复盘次数` 转为整数、`深层错因` 转为数组、`高价值题` 转为布尔、`首次复盘`/`最近复盘` 转为 `YYYY-MM-DD`，并读取最新正文），把原观察放入 `prior_attempts` 后执行 `gate` → `manifest` → `preview` → 确认 → `--manifest`。若误重放第 1 天的旧 `manifest.json`，脚本会识别冲突并拒绝覆盖第 2/3 天进度。

## 批次正文与本地 Markdown 格式

- 使用当前入口同目录的脚本和合约。若历史粒度不足、同日有多次真实作答且无法无损表达，保留原始证据，暂停冲突记录并说明，不编时刻、不挪日期、不把不同作答并成一次。
- 校验器的可见文字字段禁用反引号。简单行内数学用 `$x^2$`，分式、积分、矩阵等复杂公式用独立的 `$$…$$`，中文说明写在公式外。指纹与数据库属性保留纯文本。
- 正文使用标准 Markdown 与原生 LaTeX（`$...$` 与 `$$...$$`）。在 `live`、`old_entry`、`actual` 中保持同一种公式写法，避免读回比对失配。
- 对脚本生成的相邻段落沿用单换行。保留原生公式、表格和页面引用，回读检查其实际内容。

## batch.json
顶层：
```json
{"protocol":"kaoyan-math-review-bundle-v3","batch_id":"本批内部标识","exam":"数学二","questions":[],"summaries":[],"transfers":[]}
```
可仅含 questions、仅 summaries、或 questions + transfers；顶层 `exam` 可选（`数学一`／`数学二`／`数学三`／`数学`，作为批内各题省略 `exam` 时的默认值）；普通正确新题 write=false 仍可作迁移证据。

每个 question：
- key、title、exam（可选，合法值 `数学一`／`数学二`／`数学三`／`数学`，省略时继承 `batch.exam`，新建未提供时默认 `数学`；既有行已有显式卷种时，不同卷种或回退为 `数学` 会被拦截）、module（高等数学／线性代数／概率论与数理统计）、chapter、stem、feedback、old_cause_change、next_action。
- write：是否拟保存该题；source：page_id、page_title、question_label、url（支持本地相对/绝对路径或 HTTP(S) URL，禁止空白以及 `javascript:` / `data:`）。未映射时 write=false，可先反馈。保存前主智能体必须实读来源，确认唯一题目；程序按相同规范计算稳定标识。
- observation：attempt_at（本地日期 YYYY-MM-DD，按 `profile.json` 时区，不记具体时刻）、outcome（独立做对／提示后做对／蒙对／做错／卡住／证据不足／未提交）、no_hints、key_steps_complete、verified（三者布尔）、evidence（具体作答依据）。日期未知时采用首次确认本次作答的日期，不冒称真实做题日期；重试和同次补充必须保留该值。
- prior_attempts：从实时原题历史提取的 observation 列表，每次逻辑作答只出现一次。旧记录不能证明无提示和完整过程时不计为独立过关。history_complete 表示全部相关历史已读，不能因缺字段省略一次失败。历史传输验证不作为原题重做插入列表。
- event：new 或 correction。correction 必须保留原 attempt_at，prior_attempts 包含被更正原观察，old_entry 是该次完整、确认归本 skill 管理的原正文段。new 必须是新作答；不确定是补充还是重做时先问一句，不用文件名变化猜测。
- unresolved_causes：当前所有未解决机制清单，不能只核对 F1 忽略其他历史机制。mastery：主智能体评估的 B／C／D 值，本次卡住只能 C／D；程序只在完整历史、不同日期最近两次独立过关且无剩余机制时自动升 A。
- deep_dive / remove_deep_dive：`deep_dive` 为错题深讲正文（report-template.md），新建错题行必填；二刷仍错／卡住而旧行无深讲时也传；只能用 #### 或加粗作小标题，经可见内容与公式校验后追加在作答记录的“深讲”下。`remove_deep_dive`（可选布尔值）仅允许在 `event="correction"` 且 `old_entry` 已有深讲时设为 `true` 以移除该深讲，不可与 `deep_dive` 同时传入。
- diagnosis：可选，恰含 错误类型、深层错因、核心诊断、错因机制指纹；沿用合法枚举与 F1／可选 F2 语法，diagnosis_confirmed=true。正确二刷不传 diagnosis，保留旧分类；新错因才更新。新入库题必须有确认诊断。
- recurrence：可省略／null。指定时 history 包含 coverage_complete=true、reason、references（已确认旧题链接列表）；首次出现另要求 potential_matches_resolved=true。原题重做不传“已通过新题验证”，该值只能走 transfers。检索不足时省略，保留旧状态；若旧状态为已通过新题验证但本次失败，必须先完成其复发判定才能保存该题。
- summary_page_id：可选，必须是本批指定更新的归纳页；若提供，在归纳页成功回读后才能执行关联记录更新，否则保留旧最近报告。
- 更正非最近一次作答时读取并重新核对完整后续序列；mastery／recurrence 必须反映最新状态。旧次诊断更正只改该次正文，不覆盖最新分类；用反馈写明更正的具体错因。

## transfers
每项 target_key（旧题稳定标识）、question_key（本批正确新题 key）、verified_at（确认本次验证的日期，重试不变）、target_history_complete=true、target_latest_attempt_at（从完整历史确认的旧题最近一次作答日期）。新题作答不得早于旧题最近作答日期，验证确认不能早于新题作答，避免用先前成功掩盖后来的复发。
tracked_mechanisms 是旧题完整相关历史中的所有待追踪机制；verified_mechanisms 和 remaining_mechanisms 必须不重叠并完整覆盖 tracked_mechanisms。不能为通过验证而省略未解决机制。
old_evidence、relation_action、new_evidence、feedback 是具体证据和自然语言结论，不可仅填标签。同源判定由主智能体核对；脚本只验必要证据及集合关系。
只有 remaining_mechanisms 为空才能对整题设 A 和已通过新题验证；否则只追加正文。同一旧题多个验证合并一个写目标；当前重做也在此题时合并操作，其原题计数只按当前 new 作答加一次。
验证更正用 old_entry 锁定完整受管验证段；若否定既往已通过结论，不能用部分验证分支保留旧 A，必须先作为显式纠正重新评估该旧题，不能静默降级或保留错误结论。

## summaries
每项 page_id、kind（paper／cross_year）、exam（可选，`数学一`／`数学二`／`数学三`／`数学`，决定受管标题 `## {卷种}真题归纳` 或 `## {卷种}跨年归纳`；省略时由覆盖说明推断，缺省为 `数学`）、user_designated=true、body（归纳正文，无 H1/H2；可用 H3）、coverage_note（可见覆盖说明）、source_refs（链接列表）。
covered_questions、submitted_questions、personal_questions 是年份卷别+题号的唯一列表，个人诊断 ⊆ 已提交 ⊆ 覆盖。
complete_paper 默认 false；为 true 时需 inventory_verified=true 且 expected_questions 与 covered_questions 精确相同。exact_score 可省略；指定时须 scoring_basis。
old_entry 是完整已确认 skill 受管区，首次追加用空字符串。后续提交应是合并后的完整归纳，不是仅新增题的片段；保留未更新题和用户内容。来源和覆盖对应正文仍需主智能体核对，校验器不能从任意自然语言证明语义正确。

## live.json 与 actual.json
纯本地工作流推荐直接运行 `python -B scripts/local_store.py --export-live live.json --keys "稳定标识1,稳定标识2"` 生成 `live.json`，避免手工转换日期、列表和布尔值出错。如对接外部存储，则由主智能体统一把返回值转为规范语义值（选择→名称、富文本→全文、日期→YYYY-MM-DD、URL/路径→字符串、空→null），正文保留完整内容及顺序。
snapshot 的字段恰为 page_id、title、url、parent_id、properties（包括所有现存属性）、body（完整规范正文）。未知用户属性同样保留。

live：
- schema_signature：本地库为 `"local-math-store-v1"`（外部库为其 schema 规范哈希）；database_page_id 为本地标识 `"local-math-store"`（外部库为父页面 ID）。
- rows：每个待写稳定标识映射至精确查询结果数组（0／1／多条），零条也必须明确提供。既有行必须含全部原 workflow 属性，空字段也以 null 保留。
- new_row_defaults：可选，用 schema 建立新行的默认属性值；若有用户额外列需包含其空值／默认值。
- pages：每个归纳页 ID 映射完整 snapshot；只允许更新已存在页面。
- readonly_page_ids：只读比较行，不含已在本批预览中列出的迁移目标。
所有来源映射、旧受管段所有权和历史证据必须先核实，缺口只暂缓相关目标，记录在预览说明中。

actual：
- schema_signature；
- targets：manifest 每个 operation.key 对应完整回读数组。新行同样精确查询稳定标识，不以创建响应代替；summary 用指定页 ID 回读。
- mutation_page_ids：本批实际已变更页面 ID 去重列表（包含新增行返回 ID）。
reconcile 比较全部预期属性及完整正文，检查唯一性、目标范围和 schema；新行忽略本地存储分配的页面 ID／路径。不存在归纳页的批次无需报告占位符。
