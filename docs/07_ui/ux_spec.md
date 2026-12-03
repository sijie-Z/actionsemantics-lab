# UI/UX Specification — Three Primary Views

## 1. Design principle

本产品不是普通后台 CRUD。核心视觉要将协议事件、Agent 决策与真实业务效果放到同一可解释证据链。界面应偏向现代开发者工具：深色/浅色主题、清晰层级、紧凑但可读、颜色仅用于状态和异常。

## 2. Information architecture

MVP is single-user and has one local workspace shell. The database/API model persists Projects, not a separate Workspace resource; do not add workspace CRUD endpoints unless an ADR changes the product scope.

```text
Local Workspace Shell (single-user; not a persisted Workspace entity)
├── Projects
│   ├── Targets
│   ├── Contracts
│   └── Scenarios
├── Runs
│   ├── Scenario & Contract Lab
│   ├── Effect Timeline
│   └── Reliability Matrix / Report
└── Settings
    ├── Agent Profiles
    ├── Credentials (references only)
    └── Local Runtime / Health
```

## 3. View A — Scenario & Contract Lab

### Layout

- 左侧 40%：Effect Contract YAML editor。
- 右侧 60%：Scenario run configuration。
- Top bar：Project / Target / Protocol profile selector。
- Footer：validation errors、schema version、save status。

### Components

1. Contract editor：schema-aware YAML editing, line errors, contract preview。
2. Target card：Target URL（遮罩）、allowlist status、protocol profile、last health check。
3. Agent profile selector：Scripted / configured LLM profile；显式显示模型名称/版本和 cost cap。
4. Fault timeline builder：fault type、layer、scheduled offset、duration、Seed、enabled flag。
5. Oracle config：只读 Oracle profile reference、可读实体范围、最大观察时间。
6. Run summary：会触发哪些层的故障、是否会产生测试业务写效果、是否只在 sandbox。

### Interaction

- 保存前必须 validate Contract 和 Scenario。
- 公网目标不允许默认执行；需要 approved staging profile。
- 点击 Run 时生成 immutable scenario snapshot。
- `dry-run` 显示计划不发送网络请求。

## 4. View B — Three-Lane Effect Timeline（核心视觉门面）

### 三条泳道

1. **Agent / Client lane**：用户目标、模型决策、工具调用、状态查询、重试、最终回复。
2. **MCP Protocol / Server lane**：HTTP POST、Mcp-Method/Name、JSON-RPC request、SSE open/close、cancel observed、server execution phase、response status。
3. **Business Effect / Oracle lane**：refund_case_id、business effect commit、effect_id、Oracle snapshots、read visibility、actual total/count。

### Timeline behavior

- 同步时间轴，支持按 `occurred_at` 与 `observed_at` 切换。
- 不同 ID 使用同一颜色族但不同标签。
- 通过关联线展示 Action → Attempt → Request → Execution → Effect。
- 每条关联线显示 `link_method`（EXPLICIT / CONTRACT / HEURISTIC / UNKNOWN）和独立的 evidence `confidence`（HIGH / MEDIUM / LOW / UNKNOWN）。
- `UNKNOWN` 必须明显可见，不允许用绿色表示。
- 点击事件打开侧栏：raw sanitized payload、protocol revision、headers/body diff、source, timestamp, event IDs。
- 支持过滤 fault、tool、attempt、effect、protocol revision。
- Late Commit 以垂直 marker 标注 scheduled/fired/committed 时间。

### Empty/error states

- 没有 Oracle 数据：显示“无法验证业务效果”，不是“0 effects”。
- Trace 关联不够：显示分离的轨迹，不自动连线。
- 读模型延迟：显示 `PENDING_VISIBILITY`，不显示 FAIL。

## 5. View C — Reliability Matrix & CI Report

### Matrix dimensions

- Protocol revision。
- MCP client/Agent profile。
- Contract version。
- Fault scenario.
- Idempotency policy.
- Reconciliation policy。

### Metrics

- Duplicate Effect Rate。
- False Success Claim Rate。
- False Failure Claim Rate。
- Unknown Outcome Rate。
- Reconciliation Success Rate。
- Attempts per Logical Action。
- Cost and duration（仅 LLM profile）。

### Reports

- Summary / verdict。
- Environment and version manifest。
- Scenario/Contract snapshot hash。
- Fault schedule and actual fault timestamps。
- Agent transcript excerpt (redacted)。
- MCP protocol event list。
- Backend Oracle snapshot / diff。
- Violated invariant list。
- Replay command and seed。
- JUnit XML / JSON / HTML export。

## 6. Static read-only Online Demo

- 首页提供预录实验列表。
- 无登录/无 API Key 查看。
- 禁止创建任意 Target、禁止触发 live run。
- 只读呈现 synthetic data。
- Demo 数据集至少包括：normal refund、post-commit response loss、late commit + read lag、same key mismatch。

## 7. Accessibility and usability

- 键盘可达所有关键操作。
- 颜色不能是唯一状态编码，使用 icon + label。
- 时间轴提供列表替代视图。
- JSON/YAML error 指向行列。
- 长事件列表虚拟化，不一次渲染全部原始 payload。
- 移动端可查看报告，但 Scenario builder 以桌面端优先。
