# 选题决策历史与冻结理由

本文记录为什么项目从最初候选收敛到 ActionSemantics Lab，供 Coding Agent 理解产品定位，不要在实现中重新发散。

## 1. 原始选择标准

项目必须同时满足：

1. 处于热门技术中的前沿交叉点，而不是已普及的基础 RAG / 单轮聊天 / 普通 Agent 套壳。
2. 覆盖真实工程技术，不为堆栈而堆栈。
3. 有清晰、可以一句话解释的产品定位。
4. 有需要自主设计和实现的技术核心。
5. 最终是独立、完整、可运行、可部署的软件，而不是 Demo 代码。
6. 适合 AI Full-stack / Agent Engineering / Backend Platform 求职，并能够解释每个关键工程取舍。
7. 竞品存在不等于否决；但如果只是组合已有项目，没有可验证的增量，也不立项。

## 2. 为什么不做最初的三个方向

### Computer Use + MCP Desktop Assistant

桌面操作、视觉 GUI、MCP、长期记忆等已出现大量成熟产品/开源项目；个人项目容易变为桌面 Agent 集成，跨平台和权限问题会吞噬工程时间。可作为未来工具目标，不作为主产品。

### Multi-Agent Coding Sandbox / Coding Agent Harness

Coding Agent Harness 与异步多 Agent 执行已经高度活跃。OpenHands、Codex/Agents SDK 生态、各类 Coding Agent Manager 和 Context 工具覆盖了大量底层能力。ProofRail 的 Context Capsule / Memory / Sandbox / Verification 组合也与 Atlas、CGH、CATT、Agent Effects Testkit、Locus 等产生明显重合。

### Multimodal Desktop Memory

产品体验有吸引力，但屏幕录制、隐私、端侧模型、音视频实时处理和长期存储扩大范围，容易做成技术展示而非独立工程产品。

## 3. 为什么不继续做 InvariantLab / 通用 MCP Chaos Workbench

形式化验证、工作流状态机、MCP Fault Injection 和故障观察已经有 Specular、RefineAct、MCP Failure Lab、MCP-Injector、Statewright、Agent Chaos、AgentCheck 等方向。纯 TLA+/Z3 也会让项目变成偏学术的模型研究，与目标 AI 全栈岗位的重心未必匹配。

## 4. 为什么不做 WebMCP Studio

WebMCP 生态有 Chrome 官方 webmcp-tools、Microsoft Edge WebMCP Labs、WebMCP Inspector 及第三方 Playwright / lint / audit 工具。浏览器实验 API 和 Headless 适配限制也使它更窄、更容易受规范变化影响。除非目标岗位是浏览器工具链，否则不作为旗舰主方向。

## 5. 为什么保留 ActionSemantics

Agent 通过工具改变外部世界后，工具调用的结果不只是文本：业务系统可能已经提交、仍在处理中、部分完成、响应丢失或读模型尚不可见。MCP 的 Streamable HTTP 协议生命周期、取消和 SSE 行为与下游业务提交边界存在跨层关系。

相关研究（LIMBO、Idempotency Is Not Recovery）、MCP SEP 讨论以及真实服务问题说明：模型、Harness、工具契约、幂等键、状态协调和副作用证据共同决定行为。该问题有现实的后端/平台工程内容。

但 ActionSemantics 并非全球首创：CATT、Agent Effects Testkit、MCP Failure Lab、AgentCheck、Locus、LIMBO、IdempotencyBench、ConsequenceBench 等均覆盖相邻部分。因此采用更窄定位：

> MCP Stateful-Write Lifecycle & Commit-Boundary Testing Workbench（profile-scoped behavior checks only; not full MCP conformance or certification）。

## 6. 仍需证明的差异化假设

联合测试面：

1. MCP Streamable HTTP revision / request-stream / cancellation / header-body 语义；
2. 由受控 Reference Server 提供 commit phase、detached late commit 和 read visibility hooks；
3. 独立 Oracle 观察 durable business effects；
4. 用 evidence-backed correlation 将 protocol request 与 backend effects 对齐。

该联合能力必须与当前版 CATT、Agent Effects Testkit、MCP Failure Lab、AgentCheck 实际代码比较。若最近邻能完成同一链路，则不得仅靠 UI 或文案声称差异；应做适配器/上游扩展，或停止独立平台假设。

## 7. 冻结规则

方向冻结不代表不做技术审查。只允许因以下原因调整：

- 官方规范或 SDK 的实际行为与文档假设冲突；
- Gate 0 无法完成协议/代理的核心路径；
- PoC 竞品 parity gate 证明增量不存在；
- 安全或隐私边界无法满足。

不允许因为又发现一个使用 MCP / Agent / Dashboard 的 GitHub 项目就自动换题。应先判断它覆盖的具体层、实现状态、协议路径和证据等级。
