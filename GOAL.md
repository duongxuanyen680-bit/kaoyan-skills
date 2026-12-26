# GOAL · kaoyan-skills 架构降熵与规范治理

## 原始目标

对整个代码库进行系统性的架构降熵、规范化归一、模块解耦和复杂度治理，将其逐步演进为一个高度规整、极易理解、极易维护、适合大量 Agent 并行开发的工程系统。

核心思想：假设今天是产品诞生的第一天，但已经知道当前所有真实需求、业务约束和产品形态。通过安全、渐进、可验证的重构向理想状态收敛。

## 七项工程属性

1. **Single Source of Truth**：每种业务规则、数据定义、配置、状态和设计规范拥有唯一权威来源。
2. **Canonical Implementation**：同一语义、同一职责只保留一种标准实现；保留有真实调用方或明确契约要求的兼容能力。
3. **Deep Modules**：将复杂性封装在内部，通过简单稳定的接口暴露能力，减少浅模块和透传层。
4. **High Cohesion, Low Coupling**：模块职责、所有权与依赖方向清晰，消除循环依赖、隐式耦合与跨层访问。
5. **Locality of Change**：修改一个业务概念时尽可能只改一个逻辑位置。
6. **Deletion over Accumulation**：引入新标准实现时同步迁移旧调用方并删除旧实现，禁止新旧并存。
7. **Enforceable Architecture**：把确立的规范转化为机器可执行的检查（静态校验、AST 约束、同步守卫、契约测试与 CI）。

## 本仓库硬约束

- **单技能独立可拷贝**：`skills/<name>/` 任意目录复制到仓库外后，必须仅依赖 Python 3.10+ 标准库独立运行（`kaoyan-hv-analysis/scripts/md_to_pdf.py` 的可选 `fitz` 除外）。严禁在 `skills/*/scripts/*.py` 中导入仓库根 `scripts/` 或跨技能模块。
- **共享权威源**：跨技能共享逻辑唯一权威源码放在 `scripts/shared_plumbing.py`，通过 `python -B scripts/sync_shared.py --write` 同步，并以 `--check` 防漂移。
- **单文件离线看板**：`skills/kaoyan-dashboard/assets/template.html` 保持单文件离线架构，不拆分为外部 JS/CSS 构建流水线。
- **文本与隐私门禁**：所有文本文件使用无 BOM UTF-8 与 LF 换行；禁止提交本地盘符路径、客户端私有路径、UUID、令牌或坏链。
- **外部契约不变**：不破坏既有 CLI 参数、持久化 CSV/JSON 格式或历史数据可读性。
- **不推送、不改历史**：只在隔离 worktree 分支 `architecture_entropy_reduction` 按波次提交。

## 执行循环与 Deletion Test

扫描 → 发现架构熵和规范偏离 → 分析调用方与依赖 → 选最低总复杂度方案 → 建立基线/测试 → 完整迁移 → 删除旧实现 → 复审与验证 → 编码防回归约束 → 记录并进入下一轮。

每一层抽象必须经受 Deletion Test：删除这一层，复杂性会消失，还是扩散到调用方？

## 验收标准

- 每种核心业务概念拥有明确的权威实现。
- 每个核心模块拥有清晰的职责和公开接口。
- 同一语义不存在未经说明的多套实现。
- 核心模块间不存在未经批准的循环依赖。
- 业务逻辑与外部服务、客户端私有环境合理解耦。
- 新增功能可以在明确的模块边界内完成。
- 关键架构规范具备自动化防回归检查（`scripts/verify_repo.py`、`scripts/sync_shared.py`、`scripts/test_contracts.py`）。
- 所有现有功能、数据兼容性和对外契约得到保留。
