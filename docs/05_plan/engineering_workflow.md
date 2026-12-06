# Coding Agent 工程执行规程

本文件与 `START_HERE_FOR_AGENT.md` 配合使用。目标是让开发 Agent 能持续完成工程任务，但避免一次生成整个项目造成空壳。

## 1. 每个任务的标准循环

1. 读取对应 PRD/ADR/Schema 与依赖任务。
2. 用不超过 10 行说明准备修改的模块、验收标准和风险。
3. 实现最小垂直切片，不扩张范围。
4. 新增/更新自动化测试。
5. 运行相关 unit/component/integration tests。
6. 运行 lint/typecheck。
7. 更新 `docs/IMPLEMENTATION_STATUS.md`，附命令、结果、commit 或测试日志路径。
8. 输出剩余风险和未完成项。

## 1.1 Git Flow and issue→PR rule

- 分支模型：`main`（可发布，保护）、`develop`（集成，保护）、`test`（预发布/联调）、`feature/ASL-XXXX-slug`（一个 issue 一个分支）、`release/vX.Y.Z`（develop→main，打 tag，再回 develop）、`hotfix/ASL-XXXX-slug`（main→main+develop）。
- `test` 只从 `develop` 快进或合并 `develop`，用于 real-stack、浏览器、跨版本兼容性验证；不直接在 `test` 上提交功能代码，也不把 `test` 的提交反向合并到 `develop`。发布前以 `test` 的验证结果作为 `develop → main` 的候选证据。
- 功能/fix 分支一律从 `develop` 拉出，PR 目标 `develop`；`test` 与 `main` 不接受功能分支直连 PR。
- PR 合并后删除功能分支（需维护者确认）；`test` 在每次 `develop` 更新后快进，保持与 `develop` 同源。
- 一个 issue 对应一个 PR；PR 标题带 issue 编号，正文必须 `Closes #<issue>`。
- feature→develop 用 squash merge；release/hotfix→main 用 merge commit + annotated tag。
- 禁止直接 push `main`/`develop`；禁止 force-push 共享分支。
- PR 必须全绿：lint、typecheck、unit、integration、protocol、fault-deterministic、e2e smoke、security、contract validation，以及 CodeQL、dependency review、secret scanning、AI review；所有 conversation resolved。
- 每个 PR 必须附验收命令、输出摘要、证据路径；没有证据不算完成。
- 详细门禁与 Supervisor×Executor 流程见仓库根 `_orchestrate/02_开发执行方案_GitFlow_Supervisor.md`（编排目录，不属于产品运行时）。

若当前 Agent 工具支持 Git branch/worktree，按 issue 建分支；否则每个 issue 至少创建一个独立 commit，并仍走 PR 流程。

## 2. Test-first development（先写测试，再实现核心语义）

默认采用 red → green → refactor：

1. 先写一个会失败的自动化测试，确认失败原因是目标行为缺失，而不是环境、导入或拼写错误。
2. 写最小实现让测试通过；不顺手扩张范围。
3. 重构并保持全部测试通过；补正/负路径以及 timeout、cancel、cleanup 分支。
4. Bug fix 必须先有一个复现该 bug 的失败测试；没有失败测试的修复不算完成。
5. 测试与实现放在同一个 PR；禁止先合并实现、再把测试留到后续 PR。

以下模块必须先写失败测试（UI-only 工作可以测试与实现并行，但核心语义不行）：

- header/body consistency；
- cancellation vs commit phase distinction；
- same key/same payload；
- same key/different effect payload；
- read-lag => UNKNOWN/PENDING；
- Oracle read-only permissions；
- deterministic fault schedule；
- correlation confidence downgrade；
- replay only to sandbox。

## 3. Definition of Done

一个 backlog task 只有同时满足以下条件才可标记完成：

- 实现已提交；
- 核心语义的失败测试在实现前已经存在（TDD），且测试与实现在同一个 PR；
- 自动化测试覆盖正/负路径；
- timeout/cancel/cleanup 分支得到处理；
- 结构化事件和错误码存在；
- 文档/Schema 已同步；
- 本地可复现命令已经验证。

只生成页面、Mock JSON、未接后端的按钮、无真实 Oracle 的“测试通过”，均不算完成。

## 4. 依赖与架构变更纪律

- 增加大型依赖前先检查现有依赖和 reuse register。
- 协议版本、身份模型、数据权限、Oracle 真值来源、故障注入所有者变化，必须写 ADR。
- 依赖版本只允许通过 lockfile 更新；记录 MCP SDK、Node、Postgres 版本和 commit。
- 不允许 `latest`。
- 单 Worker / PostgreSQL 的决定在没有实际瓶颈测量前不改变。

## 5. 进度报告模板

```text
Task: ASL-xxxx
Status: DONE | BLOCKED | PARTIAL
Changed files:
Tests run:
Test output:
Acceptance evidence:
Known limitations:
Next dependency:
```

## 6. 发现规格冲突时

- 优先遵循官方 MCP 规范，而非本包中对规范的二手描述。
- 先记录冲突和来源链接，创建 ADR 或 issue。
- 不自行“猜一个兼容行为”。
- 更新协议矩阵、测试与文档后再继续。
- 包内文档冲突时，优先级为：`docs/05_plan/acceptance_gates.md` + `GATE_MAP.md` > `docs/05_plan/contract_freeze_2026-12-03.md` > `state_model.md` > PRD > 其他文档。
- 每个 Gate 完成后停下，等监督方读回验收；不得自行跨 Gate。


## Local auth and DB grants are implementation gates

Before exposing the UI or Control API, implement `docs/08_operations/local_authentication.md` exactly: FastAPI Bearer auth, fixed same-origin BFF paths, signed HttpOnly local session, CSRF/Origin/Fetch Metadata checks, and no browser-visible control token. Run negative permission tests against the actual LOGIN roles in `database/roles.sql`; static review of group-role GRANT statements is not sufficient.
