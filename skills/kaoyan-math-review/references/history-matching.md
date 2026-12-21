# 历史机制对照

原题二刷先读其精确唯一记录及相关完整历史，不默认跑跨题检索。新题旧因／新题迁移按下述检索执行。

## Mechanism fingerprint

Use `kaoyan-math-mechanism-fingerprint-v1` in this exact order:

```text
F1{机制族=<chapter-independent mechanism>｜最早误判=<earliest unsupported judgment>｜决定性关系=<local mathematical relation>｜缺失动作=<observable exam action>｜失分后果=<route or score consequence>}
```

Append `；F2{...}` only when the second error could still occur after correcting F1 and has its own decisive relation, missed action, and consequence.

Requirements:

- Use a stable cross-chapter mechanism family, not a chapter name, taxonomy label, slogan, or personality judgment.
- State a concrete formula, theorem condition, sign relation, rank relation, or invariant.
- Make the missed action observable on scratch paper.
- Store the fingerprint as plain readable Math II text in `RICH_TEXT`; do not use LaTeX commands or formula delimiters.
- Apply `linear-algebra-boundary.md` to every linear-algebra fingerprint.


## 检索与覆盖
在本地库（记录快照.json 属性 + 正文/，见 local-store.md）查询精确身份、机制族、同义表达、关系到动作、分类兜底五个渠道，按题目标识去重。分类仅发现候选，不证明同源。按题目中的决定性关系、易混表述和具体失误动作排优先级，同时关注最早暴露与最近变化。结合候选量分批筛选，必要时检索正文、跨章找同义动作或回读旧题图。逐条核实可能改变判断的候选，记录还缺哪些材料。只有相关证据已核完，或剩余候选均有依据排除，才可结束检索并称覆盖完整。仅找到几道相似题或命中摘要不能证明首次出现。

精确身份重复阻止相关保存。搜索摘要字段缺失时用完整当前快照按 ID 回填；映射不上或指纹空缺就记证据缺口，不手改审计数字。主智能体可根据具体数学排除无关候选，记录简短依据；不要仅凭标题排除可能的同源题。

完整证据取相关历史条目、题干、用户过程及可用旧报告题目段；新记录没有报告是合法的，以题目页短历史和来源作答作为证据。不抓全部旧报告全文。缺失关键过程则证据不足。

## 同源标准
同时核对最早误判、决定性关系→缺失动作及导致的卡点／失分，当前和历史原始材料均支持才能认定。同章节、公式、标签、最终计算错、相同题号都不能单独证明；允许跨章跨模块，但解释用具体考场动作。

“首次出现”要求上述渠道完整且所有潜在决定性候选已解决；“仍在重复／有所改善”要求已确认同源证据；材料不足仅暂缓受影响状态，不封锁已核实作答反馈。

## 新题验证
新题须身份不同、无提示且关键推导完整。给出旧机制、新题对应条件／动作、无复发证据。用户确认中逐条列出旧题，不用标签批量更新。只有所有待解决机制均有证据通过，才可设置整题“已通过新题验证”与 A；否则仅追加具体机制的验证记录。

旧题迁移更新不改原题计数、首次／最近复盘日期、来源、分类或原诊断；验证日期写入正文。默认正确新题不入错题库。当前重做行也需写迁移变化时合并成该行单一目标，不重复建两个操作。

## 跨年考法
考法相同和个人错因相同分开判断，返回条件差异、代表年份卷别／题号链接、覆盖范围。未提交作答不推断个人错误，只有归纳摘要而无关键题干时不能作可靠机制比较。
