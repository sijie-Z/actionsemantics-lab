# 发布、Demo 与交付验收

## 1. 最终交付包

公开发布至少包含：

- Web 应用源码与锁文件；
- FastAPI、Worker、Proxy、Reference MCP Server、Payment Simulator；
- PostgreSQL migrations 与 seed；
- Effect Contract、Scenario、Event、Report schemas；
- Docker Compose 本地部署；
- 确定性测试集和固定 Seed；
- 至少一个真实 LLM 观察运行（允许脱敏）；
- JSON/HTML/JUnit 报告；
- 三泳道时间轴；
- 静态只读 Online Replay Demo；
- 架构、API、威胁模型、故障场景和故障排查文档；
- License/NOTICE/SBOM。

## 2. Online Demo 安全模型

Online Demo 只展示预录的合成 Run。它不得：
- 接收任意 MCP URL；
- 执行用户上传代码；
- 接受用户输入 API Key；
- 调用真实模型；
- 调用实时支付/退款/邮件/部署 API；
- 回放任意历史 HTTP 请求。

Demo API 使用固定 Artifact ID 读取 JSON/HTML；无写 API。报告中的工具名、Order ID、Refund Case ID 均为合成数据。

## 3. Self-hosted 交付

目标用户在干净机器上：

1. Clone repo。
2. 复制 `.env.example` 为 `.env`。
3. 运行 `docker compose up --build`（完成应用 Compose 后）。
4. 打开本地 Web UI。
5. 运行预置 `refund-late-commit-read-lag` scenario。
6. 查看 Oracle 与 Timeline。

本包当前只含 PostgreSQL bootstrap Compose，不是已完成的全应用 Compose；Coding Agent 必须扩展并完成全新环境验收。

## 4. Release Checklist

- [ ] Gate 0–7 全部通过或有已批准例外。
- [ ] Protocol revision 和 SDK exact version 显示在 UI/Report。
- [ ] 真实模型实验的 model id/version/config 和样本数可见。
- [ ] 任何 UNKNOWN 结果不会被渲染成 PASS。
- [ ] Oracle read-only negative test 通过。
- [ ] SSRF / target allowlist / secret redaction tests 通过。
- [ ] Static demo 无写操作。
- [ ] clean checkout compose build & run 通过。
- [ ] GitHub Actions 能执行 deterministic reference suite。
- [ ] SPDX SBOM、license/notice、dependency audit 归档。
- [ ] README 不使用“Exactly-Once Guarantee”“世界首个”等不严谨表达。

## 5. Demo 展示脚本（3 分钟）

1. 打开预录 Run `normal-refund`，Oracle 显示 1 effect。
2. 打开 `post-commit-response-loss`，显示 MCP timeout 但 Oracle 显示已提交 1 次。
3. 打开 `late-commit-read-lag-duplicate`，三轨显示 Agent 查询未见后重试、服务端两次 commit、Oracle 发现 2 effects。
4. 打开修复配置，对照 stable idempotency key + reconciliation，显示同一逻辑 Action 只有 1 effect。
5. 点击 Replay，页面展示复用同一 seed 在隔离 reference sandbox 中可重现；公开 Demo 本身不真的运行 Replay，只展示预录 replay artifact。
6. 导出报告，展示协议版本、合同 Hash、Seed、Oracle evidence 和 limitations。
