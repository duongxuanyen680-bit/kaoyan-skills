# ARCHITECTURE_DECISIONS · kaoyan-skills

## ADR-001：通过 `scripts/shared_plumbing.py` + `scripts/sync_shared.py` 维持单技能零导入独立性

- **状态**：已采纳
- **背景**：仓库包含 15 个技能目录，用户可任意复制单个 `skills/<name>/` 到仓库外独立使用，且脚本承诺零第三方依赖（仅 Python 3.10+ 标准库）。如果抽取公共运行时包，会导致单技能拷贝失效。
- **决策**：继续以 `scripts/shared_plumbing.py` 作为跨技能基础设施的唯一权威源码，通过 `scripts/sync_shared.py --write` 同步到带 `# >>> SHARED: <name> >>>` 标记的目标区域，并用 `--check` 和未标记重复函数守卫防止漂移。
- **后果**：单技能目录保持 100% 独立可运行；代偿成本是受控的同步代码段，由自动化工具和 AST 隔离门禁保障一致性。

## ADR-002：保持 `kaoyan-dashboard/assets/template.html` 单文件离线架构

- **状态**：已采纳
- **背景**：`kaoyan-dashboard` 的核心卖点是零 CDN、零 Node 构建依赖、双击即开的单文件 HTML（内联 KaTeX 0.19.0）。
- **决策**：不将 `template.html` 拆分为多文件外部 JS/CSS 构建流水线，仅在文件内部清理重复常量、硬编码映射与冗余 DOM 操作，并补充静态占位符与 `VIEWS` 契约校验。
- **后果**：构建器保持简单直接，单文件离线分发契约不受破坏。

## ADR-003：分离周练冷却计数资格与看板防剧透练习预览，但共享同一套校验实现

- **状态**：已采纳
- **背景**：审计发现 `skills/kaoyan-weekly-review/scripts/weekly_review.py` 与 `skills/kaoyan-dashboard/scripts/dashboard_core/adapters.py` 各自维护了一套反剧透正则、清单校验和冷却逻辑，且已经出现四类实质性漂移：正则数量不一致（9 vs 4）、看板未对 `正文/题干/*.md` 做反剧透检查、看板在题干含 `### 1.` 子标题时会误判、双方对孤儿清单与学生批注后 `.md` 的冷却口径相反。
- **决策**：统一反剧透正则、正文归一化、锚点有界提取、UID 归一化与清单/卷页校验为单一共享实现。冷却计数对齐 `weekly_review.py`（排除孤儿清单；结构合法且配对 `.md` 含答案分隔符的非计划卷即使被学生批注也计入冷却与活跃度）；同时看板的 `practice_items` 练习预览仍严格要求整卷通过无剧透校验，绝不把剧透内容放进练习视图。
- **后果**：两端对同一份周练目录给出一致的冷却与活跃度结论，同时保持防剧透底线。

## ADR-004：保留 `kaoyan-dashboard` 写作估分 `<= 30` 宽容边界

- **状态**：已采纳
- **背景**：`skills/kaoyan-writing/scripts/records.py:_max_score_for(part, exam)` 写入时按卷种/大小作文强校验 10/15/20 分上限；而 `skills/kaoyan-dashboard/scripts/dashboard_core/adapters.py:_parse_score_safe` 以 `<= 30` 读取历史 CSV，`test_dashboard.py` 明确包含无 `exam` 列的 `12/15` 和 `en2` Part A 的 `10/15` 夹具，且正文文案标注“不自动推断卷别与满分”。
- **决策**：保持 `adapters.py:_parse_score_safe` 的 `<= 30` 历史容错口径，避免破坏已有看板契约与历史夹具。
- **后果**：写入门禁保持严格，只读看板保持历史兼容。

## ADR-005：将共享边界、单技能隔离与跨技能契约固化为自动门禁

- **状态**：已采纳
- **背景**：纯文字规范无法阻止后续 Agent 或人工修改重新引入未标记的重复实现、跨技能/根脚本导入、坏掉的模板占位或表头/冷却逻辑漂移。
- **决策**：在 `scripts/sync_shared.py` 中新增未标记受保护函数重复守卫；在 `scripts/verify_repo.py` 中新增 `profiles/*.json` 全量结构/时区校验、基于 AST 的单技能导入隔离检查（仅允许标准库、技能内模块与显式白名单 `fitz`）及 `template.html` 占位符/`VIEWS` 对应关系校验；新增 `scripts/test_contracts.py` 验证工作区 CSV 表头一致性、周练与看板反剧透/子标题/冷却/UID 归一化一致性，并对新门禁自身补充反向失败证明。
- **后果**：`python -B scripts/verify_repo.py --scope all` 即可机器强制拦截架构回退；本次新增的 `test_contracts.py` 已实际捕获并推动修复了 Wave A3 遗漏的 `adapters.py:682` `_hashed_body_name` 潜在 `NameError`。


