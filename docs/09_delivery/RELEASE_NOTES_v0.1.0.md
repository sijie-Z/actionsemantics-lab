# ActionSemantics Lab v0.1.0-rc.1 (release candidate)

**Release date:** 2026-12-03
**License:** Apache-2.0
**Repository:** https://github.com/sijie-Z/actionsemantics-lab

This is the first tagged **release candidate** of the local-first MCP stateful-write
lifecycle and commit-boundary testing workbench. It is a pre-release; the final
v0.1.0 will be tagged after the remaining release criteria are met. It is not a production
multi-user service and does not claim full MCP conformance or exactly-once.

## Highlights

- Modern 2026-07-28 and legacy 2025-11-25 MCP Streamable HTTP paths, including
  request-scoped SSE cancellation evidence.
- Protocol-aware proxy with strict header/body and `Mcp-Param-*` validation.
- Deterministic commit-boundary faults: before-forward drop, post-commit
  response loss, timeout-after-commit, detached late commit, read-model lag and
  pre-commit cancellation.
- Synthetic refund sandbox with separate DB roles and an independent,
  column-scoped Oracle.
- Effect Contract validation, RFC 8785 fingerprints and PASS/FAIL/UNKNOWN
  evaluator.
- Six-level causal IDs, append-only events, three-lane timeline.
- Control API + Next.js BFF/UI, JSON/HTML/JUnit/Pytest reports, fresh-sandbox
  replay provisioning.
- Apache-2.0, full Compose stack, SSRF policy, 401 matrix, DB-role negative
  matrix, SBOM, secret scanning, Dependabot and CodeQL.

## Verification at this RC

- Python full suite: **59 passed**
- Gate 6 security tests: **15 passed**
- Gate 7 six-step self-check: **6/6**
- BFF unit: **12 passed**; BFF e2e: **1 passed**
- GitHub Actions: **8/8 required checks green** on PR and `main`
- CodeQL open alerts: **0**
- Full Compose and clean-volume Compose stacks: healthy
- Real-stack browser workflow: PASS

## Quick start

```bash
git clone git@github.com:sijie-Z/actionsemantics-lab.git
cd actionsemantics-lab
cp .env.example .env
docker compose --env-file .env -f infra/compose.dev.yml up -d --build --wait
```

Open `http://127.0.0.1:3000/login`, enter `ASL_UI_BOOTSTRAP_TOKEN`, and register
the Compose MCP target `http://mcp:58001/mcp` with environment `docker_compose`.

## Evidence

- [Gate map](../05_plan/GATE_MAP.md)
- [Implementation status](../IMPLEMENTATION_STATUS.md)
- [Gate 7 parity](../../_GATE_EVIDENCE/gate7_parity.md)
- [Gate 6 security](../../_GATE_EVIDENCE/gate6_security.md)
- [Supply chain](SUPPLY_CHAIN.md)
- [Dependency review](DEPENDENCY_REVIEW.md)

## RC scope and path to v0.1.0

Before the final v0.1.0 tag, remaining work includes: real-stack Playwright in CI,
worker crash/restart recovery, code-scanning coverage for JS/TS, and any issues
found while dogfooding this RC. This tag is for iteration and feedback, not a
production release.

## Known limitations

Local single-user only; API/worker holds the Oracle URL; CSP uses inline Next
bootstrap; CodeQL covers actions/python but not JS/TS; LIMBO has no public
harness; IdempotencyBench real-model pilot not run. Reports never convert
UNKNOWN to PASS/FAIL, and no exactly-once guarantee is made.
