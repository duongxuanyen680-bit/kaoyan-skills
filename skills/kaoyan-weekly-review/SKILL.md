---
name: kaoyan-weekly-review
description: 从本地各科复盘库（数学一/二/三含概率统计、英语一/二难词与阅读/完形/新题型/翻译、政治、专业课）自动按优先级与冷却规则抽题，生成独立的纯本地 Markdown 周复盘练习页与答案隔离清单，并支持批改后回写指导。科目可插拔、配额可配置，零外部软件依赖；离线多表浏览、筛选与检索交 kaoyan-dashboard。
---

# 考研跨科周复盘生成器

纯本地读取各姊妹技能的数据目录，生成可打印的 Markdown 周练试卷（`weekly-review-YYYY-MM-DD.md`）与防重清单（`manifest-YYYY-MM-DD.json`）。不依赖 Notion 或任何外部服务，也不绑定固定科目组合：只启用了 2 科或部分库尚未录入时，脚本自动跳过缺失科目并为可用科目出卷。

## 快速命令

在本技能目录下运行（若已执行 `init_workspace.py --set-default`，可省略 `--config`）：

```bash
# 1. 只读检查各科可用候选数（写作记录仅作状态展示，不抽入周练卷）
python -B scripts/weekly_review.py inspect-local [--config <profile.json>] [--format text|json]

# 2. 预览抽题计划（不落盘练习页，可导出计划 JSON）
python -B scripts/weekly_review.py plan [--config <profile.json>] [--format json|text] [--output <plan.json>]

# 3. 生成周练 Markdown + manifest JSON（可用 --plan 复用已生成计划）
python -B scripts/weekly_review.py build [--config <profile.json>] [--plan <plan.json>] --output-dir <输出目录>

# 4. 校验答案隔离与数量一致
python -B scripts/weekly_review.py validate --manifest <manifest.json> --page <weekly-review.md>

# 5. 隔离自测
python -B scripts/weekly_review.py self-test
```

常用 CLI 覆盖参数（适用于 `inspect-local` / `plan` / `build`）：`--math-dir`、`--vocab-dir`、`--reading-dir`、`--writing-dir`、`--politics-dir`、`--major-store`、`--output-dir`、`--quotas '<JSON>'`、`--cooldown-days <N>`、`--filter-current-exam`、`--now YYYY-MM-DD`。

配置发现顺序：`--config <path>` → 环境变量 `KAOYAN_PROFILE` → 当前目录 `./profile.json` → 活动配置指针（`KAOYAN_PROFILE_POINTER` 或 `~/.config/kaoyan-skills/active-profile.json`）；显式指定 `--config` 或 `KAOYAN_PROFILE` 无效时直接报错停止，绝不回退默认库。单科路径可由上述 CLI 参数或 `KAOYAN_MATH_DATA_DIR`、`KAOYAN_VOCAB_DATA_DIR`、`KAOYAN_READING_DATA_DIR`、`KAOYAN_WRITING_DATA_DIR`、`KAOYAN_POLITICS_DATA_DIR`、`KAOYAN_MAJOR_DATA_DIR` 覆盖。

## 选题与答案隔离规则

- 详见 [题源与选择规则](references/source-contract.md) 与 [页面与校验规则](references/page-contract.md)。
- 支持 `weekly_review.quotas.math_modules` 按数学模块自由配置（如数一/数三可设 `{"高等数学": 4, "线性代数": 3, "概率论与数理统计": 3}`，兼容旧版 `math_calculus`/`math_linear_algebra` 扁平键）。
- 默认配额：数二高数 5 + 线代 5，数一/数三高数 4 + 线代 3 + 概率 3，难词 20、阅读单元 1、政治 10、专业课 1。可用 `--quotas` 或 `profile.json` 调整；时区默认读 `profile.json` 的 `timezone`（缺省 `Asia/Shanghai`）。
- 冷却键始终包含卷种维度（数学 `math:<卷种>|<标识>`、阅读 `reading:<exam>|<year>|<module>|<unit>|<variant>`），确保英一/英二同题号与跨卷数学记录互不干扰。冷却隔离与“只抽当前卷种”是两个独立开关：默认保留跨卷历史待练题，需要只抽当前卷种时在 `profile.json` 设置 `weekly_review.filter_current_exam: true` 或传 `--filter-current-exam`。
- 预览与计划 JSON 会输出 `exam_profile`、`filter_current_exam`、`includes_other_exams`、`skipped_modules`，便于向考生回显是否含旧卷种及哪些科目因缺题跳过。预览（`plan` / `inspect-local`）不写练习页也不生成冷却记录。
- **严格独立纯题干白名单**：题面区按 `正文/题干/*.md` → CSV `题干` 字段 → `正文/错题/*.md` 中显式 `## 原题`/`### 原题` 区块的顺序取纯题干，绝不从复盘正文反向剔除；无纯题干时只显示安全回看提示。`validate` 会逐题校验锚点、标题与题干正文完整性，并拦截分隔线前的 `#### 完整推导`、`**深讲**`、`### 作答记录`、`解：` 及常见诊断/答案标记。

## 批改与确认后写回

- 批改阶段只批用户实际提交的作答，不改动原周练文件。
- 需要把周练结果写回各科库时，按 [分科写回契约](references/writeback-contract.md) 展示精确变更预览，**取得用户明确确认后**再调用各姊妹技能自己的本地脚本执行；缺少某姊妹技能时，仅交付可独立完成的批改反馈并说明未写回的科目，绝不直接手改原始 CSV/JSON。
- 从 `kaoyan-dashboard` 接到单题批改时，交接指令里带周练文件后缀、题目锚点和答案版本。先按题目锚点在同后缀的 `manifest` 里找到该题，再给反馈和写回预览。

## 无终端纯对话模式

- 当处于无本地终端或无 Python 执行环境时，跳过 `scripts/weekly_review.py`，请用户直接粘贴各科待复习错题/词表或导出清单。
- **绝不宣称已生成本地周练文件、写冷却记录或回写各科台账**。
- 直接在对话中按同样防剧透规则输出纯题干版周练试卷（绝不夹带答案与推导），并在批改后于回复末尾输出各科可复制的待导入 Markdown / CSV / JSONL 记录。
