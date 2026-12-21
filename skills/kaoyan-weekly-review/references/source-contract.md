# 题源与选择规则（纯本地）

## 支持的本地数据源适配器

| 科目模块 | 对应技能 | 读取文件 | 排序优先级 |
| --- | --- | --- | --- |
| `math` | `kaoyan-math-review` | `记录快照.json`（或三张 `数学*.csv`）及可选 `正文/错题/*.md` | 过滤 `A｜稳定掌握`；`仍在重复` 优先，再按 `D > C > B` 和较早复盘日期排序；按 `模块` 自动分为高数与线代 |
| `vocab` | `kaoyan-vocab` | `vocab.csv` | `新词 > 模糊 > 基本掌握 > 已熟练`，同级按到期日升序 |
| `reading` | `kaoyan-reading` | `errors.csv` | 按 `year/module/unit/variant` 聚合；存在 `未重做` / `重做仍错` 优先，再按待复盘题数降序 |
| `politics` | `kaoyan-politics` | `data/questions.csv` 或 `questions.csv` | `重做仍错 > 未重做 > 重做已对`，模拟题优先于习题集，再按 `wrong_count` 降序 |
| `major` | `kaoyan-major-recite` | `recite-store.json` | 过滤 `暂停` / `待核对`；按历史问题日数降序、最近最差自评降序排序 |

## 可插拔与冷却期

- 任何模块未启用或数据目录不存在时，状态标记为 `disabled` / `unavailable`，不会报错中断其他科目出卷。
- 冷却期默认 14 天，通过扫描 `--output-dir` 下近 14 天的 `manifest-*.json` 中的 `selected_ids` 实现。
- 默认配额为 `math_calculus: 5, math_linear_algebra: 5, vocab: 20, reading_passages: 1, politics: 10, major: 1`，可在 `workspace.json` 或 `--quotas` JSON 中覆盖。
