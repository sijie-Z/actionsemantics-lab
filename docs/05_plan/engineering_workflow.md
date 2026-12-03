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

若当前 Agent 工具支持 Git branch/worktree，按 Epic 建分支；否则每个里程碑至少创建 Git commit。

## 2. 先写测试再实现核心语义

这些模块必须先写失败测试：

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


## Local auth and DB grants are implementation gates

Before exposing the UI or Control API, implement `docs/08_operations/local_authentication.md` exactly: FastAPI Bearer auth, fixed same-origin BFF paths, signed HttpOnly local session, CSRF/Origin/Fetch Metadata checks, and no browser-visible control token. Run negative permission tests against the actual LOGIN roles in `database/roles.sql`; static review of group-role GRANT statements is not sufficient.
