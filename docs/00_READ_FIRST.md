# 从这里开始

本文件夹是交给 Coding Agent 开发 ActionSemantics Lab 的规格与实施包，不包含完整业务应用源码。它包含 PRD、竞争研究、架构、协议、数据模型、API/Contract Schema、数据库初始 DDL、PoC、完整路线图、任务 Backlog、测试策略、安全模型、UI 设计和架构图。

## 人类使用者

1. 阅读 `README.md` 了解项目。
2. 阅读 `docs/01_product/PRD.md` 确认产品边界。
3. 阅读 `docs/02_research/competitive_landscape.md` 理解为什么不做通用 Harness/Chaos Dashboard。
4. 阅读 `docs/05_plan/7_day_poc.md`、`docs/05_plan/acceptance_gates.md` 和 `docs/05_plan/GATE_MAP.md`。
5. 将整个文件夹/ZIP 交给开发 Agent，并让其只执行 Gate 0（验收语言以 `acceptance_gates.md` 为准）。

## Coding Agent

按以下顺序完整阅读：

1. `START_HERE_FOR_AGENT.md`
2. `AGENTS.md`
3. `docs/01_product/PRD.md`
4. `docs/02_research/competitive_landscape.md`
5. `docs/02_research/reuse_register.md`
6. `docs/03_architecture/` 下的架构文件和 ADR
7. `docs/04_api/` 下所有 JSON/YAML Schema 与示例
8. `docs/05_plan/7_day_poc.md`、`roadmap.md`、`task_backlog.yaml`、`GATE_MAP.md`、`acceptance_gates.md`
9. `docs/06_testing/test_strategy.md`、`scenario_catalog.yaml`
10. `docs/07_ui/ux_spec.md`、`docs/08_operations/` 和 `docs/09_delivery/`

第一步只能做 Gate 0：仓库骨架、MCP SDK v2、协议/取消 Spike、最小无故障透明 Proxy spike。严格 Header/Body 校验属于 Gate 2，不在 Gate 0。不要直接生成整个平台。
