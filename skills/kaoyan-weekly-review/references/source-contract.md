# 题源与选择规则（纯本地）

## 支持的本地数据源适配器

| 科目模块 | 对应技能 | 读取文件 | 排序优先级 |
| --- | --- | --- | --- |
| `math` | `kaoyan-math-review` | `记录快照.json`（或三张 `数学*.csv`）及独立 `正文/题干/*.md`、可选 `正文/错题/*.md`（哈希防撞文件名，兼容无碰撞旧文件名） | 过滤 `A｜稳定掌握`；`仍在重复` 优先，再按 `D > C > B` 和较早复盘日期排序；按 `模块` 自动分为高数、线代、概率统计等动态模块 |
| `vocab` | `kaoyan-vocab` | `vocab.csv` | `新词 > 模糊 > 基本掌握 > 已熟练`，同级按到期日升序 |
| `reading` | `kaoyan-reading` | `errors.csv` | 按 `exam/year/module/unit/variant` 聚合（英一/英二分离）；存在 `未重做` / `重做仍错` 优先，再按待复盘题数降序 |
| `politics` | `kaoyan-politics` | `data/questions.csv` 或 `questions.csv` | `重做仍错 > 未重做 > 重做已对`，模拟题优先于习题集，再按 `wrong_count` 降序 |
| `major` | `kaoyan-major-recite` | `recite-store.json` | 过滤 `暂停` / `待核对`；按历史问题日数降序、最近最差自评降序排序；清单同时携带 `question_id` 与 `answer_version` |

## 可插拔、卷别过滤与冷却期

- 任何模块未启用（含显式 `weekly_review.enabled_modules: []`）或数据目录不存在时，状态标记为 `disabled` / `empty` / `unavailable`，不会报错中断其他科目出卷。
- 冷却期默认 14 天，通过扫描 `--output-dir` 下近 14 天的 `manifest-*.json` 中的 `selected_ids` 实现。冷却键始终含卷种维度（数学 `math:<卷种>|<标识>`、阅读 `reading:<exam>|<year>|<module>|<unit>|<variant>`）。
- 冷却隔离与卷种过滤相互独立：默认保留历史跨卷待练题并在计划 JSON 中标出 `includes_other_exams`；仅抽当前 `profile.json` 卷种时配置 `weekly_review.filter_current_exam: true` 或传 `--filter-current-exam`。
- 默认配额由 `profile.json` 的 `weekly_review.quotas` 管理（推荐 `math_modules` 动态映射，兼容旧版 `math_calculus` / `math_linear_algebra` / `math_probability` 扁平键）：数二默认高数 5 + 线代 5，数一/数三默认高数 4 + 线代 3 + 概率统计 3，其余 `vocab: 20, reading_passages: 1, politics: 10, major: 1`，可用 `--quotas` JSON 临时覆盖。
