# 数据与指标契约（kaoyan-dashboard）

## 配置发现与启用范围

1. 发现顺序：`--config` → `KAOYAN_PROFILE` → `./profile.json` → `KAOYAN_PROFILE_POINTER` / `~/.config/kaoyan-skills/active-profile.json`。显式 `--config` 或 `KAOYAN_PROFILE` 缺失或无效时立即退出非零。
2. 范围控制：仅读取 `enabled_subjects` 中的科目目录，以及 `paths.weekly_output_dir`；禁用科目即使在 `paths` 中保留路径也不会被打开或枚举。
3. 可选 `profile.json` 扩展字段（均可选，缺失不影响构建）：
   - `exam_profile.exam_date`：`YYYY-MM-DD`，仅填写时显示倒计时。
   - `dashboard`：`title`、`output`（默认 `./views/dashboard.html`；配置于 `profile.json` 内时必须位于工作区目录内，命令行 `--output` 可显式指向工作区外）、`mode`（首版固定 `static`）、`refresh`（首版 `manual`）、`resources`（工作区相对路径清单）、`views`（具名视图预留字段）。
   - `integrations`：`notion`、`obsidian`、`anki` 状态槽位，默认 `enabled: false`、`subjects: []`；输出模型仅保留 `has_target_ref` / `has_credential_ref` 布尔状态，绝不在 HTML 中嵌入原始 `target_ref`、令牌或绝对路径。

## 七个只读适配器口径

| 适配器 | 读取策略 | 关键口径 |
| --- | --- | --- |
| `math` | 优先 `记录快照.json`，缺失才回退三张 `数学*.csv`（绝不相加）；读 `真题估分.csv` 与 `正文/` | 哈希防撞文件名（`<规范名>__<sha256前8位>.md`），旧名仅全局唯一时回退；保留 A 级题供浏览 |
| `reading` | `attempts.csv` + `errors.csv` | 校验表头与 `exam/year/module/unit/variant`；保留全对尝试与翻译估分区间；仅对 `新题型` 按 `error_group` 去重统计事件数 |
| `vocab` | 直接只读 `vocab.csv` 与 `review_log.csv`（不建文件） | 分离 `phase=first` 与 `repair`（兼容旧日志 `回炉` 推断）；过滤 `无` 并去重 `error_types`；检测 `.grade-pending` 仅提示不恢复 |
| `writing` | `records.csv` | 保留重复行与行号；去重单行 `issues`；支持可选 `exam` 列；规范化 `X/Y` 但不推断卷别或满分；异常行跳过均值并告警 |
| `politics` | `data/` 或扁平目录择一读取 | 支持 `习题集` / `肖1000` / `模拟题`（兼容缺 `source_kind` 列的旧表推断）；标出仅改状态未补 `redo` 证据的记录 |
| `major` | `recite-store.json` | 过滤 `supersedes` 覆盖事件；分离历史复习日与当前版本完成数；仅读已保存的当日计划 |
| `weekly` | `weekly-review-<后缀>.md` + `manifest-<后缀>.json` | 严格同后缀配对；校验锚点、无剧透与逐题题干；`artifact_kind=plan` 永不计入冷却；解释 `(D-N, D]` 冷却与 `D+N` 释放日 |

## 指标与新鲜度

- 所有卡片计数、今日条目和薄弱点柱条均携带 `members` ID 列表，点击后在「学习库」展示同一批记录。
- 区分 `disabled`（未启用）、`unavailable`（缺少数据）、`empty`（空表 0）、`ok`（正常），不跨单位相加异构数字。
- `--if-stale` 仅读取现有 HTML 头部前 16 KiB，对比 `input_hash`（所有已读文件字节 SHA-256 + 模板/KaTeX JS/CSS/全部 WOFF2 字体摘要 + `BUILDER_VERSION` + 配置子集）与 `as_of`（受 `timezone` 或 `--now` 控制），跨午夜即使文件未改也重建。
- 输出 HTML 经写锁（支持死进程僵死锁自动回收）与 `fsync` 临时文件后原子 `os.replace`，不额外生成副产物脚本（避免覆盖用户同目录文件）。

## 离线公式与安全

- 内置 KaTeX 0.19.0（MIT），构建时将 20 个 `.woff2` 字体内联进 `<style>`，零外网请求、零 CDN。
- `window.DATA` 与顶部 `KAOYAN-DASHBOARD-META` 注释均使用 `allow_nan=False` 严格 JSON 序列化并转义 `<`（`\u003c`）、`>`（`\u003e`）、`\u2028`、`\u2029`，模板占位符采用单遍正则替换防止跨槽位劫持；用户 Markdown 仅通过 DOM 节点生成，原始 HTML 一律按纯文本转义。
- `katex.render` 启用 `throwOnError: true, trust: false`，单式解析失败回退为可复制的 LaTeX 源码。
