# 运维与故障 Runbook（MVP）

## Run stuck in RUNNING

1. 检查 Worker heartbeat 和 last event sequence。
2. 检查 Proxy 是否仍有 active stream。
3. 检查 MCP Server / Payment Simulator 是否有 pending test job。
4. 不要把 Run 直接改成 PASS。
5. 若无法恢复，转 `ERROR` 或 `UNKNOWN`，保留未完成原因和 Oracle snapshot。

## Proxy disconnected but backend may still be running

1. 记录 downstream disconnect time。
2. 查看 upstream cancel attempted / observed。
3. 查看 server execution phase。
4. 运行 Oracle status/effect query。
5. 如果没有 authoritative outcome，标记 `UNKNOWN`。
6. 禁止盲目重放到非 sandbox target。

## Oracle unavailable

1. 不将 Oracle absence 当作 0 effects。
2. 将 Run 结果置为 UNKNOWN / ERROR（取决于故障是否发生在测试后）。
3. 保存协议轨迹，但不要做业务 PASS/FAIL 结论。
4. 修复 Oracle 后可在同一 sandbox 的只读快照上重评估；不得重执行业务请求。

## Real LLM budget exceeded

- Stop further model calls.
- Keep current state / event log.
- Run Oracle once to establish current business effect if possible.
- Mark `budget_exceeded`; do not mark failure unless contract violation is observed.

## Cleanup

- Delete only tagged ActionSemantics test containers/networks.
- Never run broad `docker system prune` automatically.
- Retain sanitized evidence according to configured retention period.
