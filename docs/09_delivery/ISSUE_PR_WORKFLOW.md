# Issue, Branch, PR and CI Workflow

This repository follows Git Flow plus the Supervisor × Executor delivery loop. The workflow is deliberately strict because "code generated" is not "acceptance passed".

## 1. Source of truth

| Question | Authority |
|---|---|
| What is accepted? | `docs/05_plan/acceptance_gates.md` (Gate 0–7) |
| Which Gate owns which Epic? | `docs/05_plan/GATE_MAP.md` |
| What are the exact tasks? | `docs/05_plan/task_backlog.yaml` |
| What is currently proven? | `docs/IMPLEMENTATION_STATUS.md` + `_GATE_EVIDENCE/` |
| What is security-critical? | `AGENTS.md`, `docs/08_operations/local_authentication.md`, `docs/03_architecture/security_threat_model.md` |

If these disagree, stop and write an ADR/decision; do not silently pick one.

## 2. One issue = one branch = one PR

```text
main
 └── develop
      └── feature/ASL-XXXX-short-slug
           ├── implementation commits
           ├── tests
           ├── evidence + status + MANIFEST
           └── PR -> develop (squash or merge commit)
```

Rules:

1. Every task gets an issue using `.github/ISSUE_TEMPLATE/gate-task.yml`.
2. Every issue gets one branch named `feature/ASL-XXXX-<slug>`; never mix unrelated Gate work.
3. The PR body follows `.github/pull_request_template.md` and links the issue.
4. `develop` is the integration branch. `main` only receives a release merge.
5. No force-push to shared branches; no direct commits to `main`.

Current remote: `github.com/sijie-Z/actionsemantics-lab` (public). `develop` and `main` are protected: required checks `lint,typecheck,test,integration,contract,compose,node,supply-chain,real-stack`, PR required, force-push/deletion disabled.

## 3. Supervisor × Executor loop

| Role | May write? | Responsibilities |
|---|---|---|
| Supervisor | No repository writes | Recon, task book, read-only verification, independent overall review, evidence acceptance |
| Executor | Yes | All code/docs/commit/push/PR writes, internal adversarial review |
| Independent reviewer | No | Runs the built artifact/tests, checks evidence and negative cases |

No self-report is accepted. Exit code 0 alone is not proof: the supervisor re-runs commands and reads the actual output/artifacts. The executor's internal review is necessary but not sufficient.

`CI_EXECUTED` in the gate-evidence manifest is delivery evidence only. It does not satisfy the supervisor re-run requirement; a Gate PASS still needs the project-defined independent supervisor artifact.

## 4. Definition of Done (every PR)

- [ ] Issue scope and Gate acceptance items are explicitly listed.
- [ ] Unit tests + protocol tests + integration tests (real PostgreSQL where relevant) pass.
- [ ] Negative/security cases are tested: 401/403, allowlist, role grants, UNKNOWN handling, Oracle credential isolation.
- [ ] `ruff check`, `ruff format --check`, `mypy services tests packages` pass.
- [ ] `python scripts/validate_specs.py` and `--check-manifest` pass.
- [ ] Evidence file in `_GATE_EVIDENCE/` contains commands, actual outputs, limitations.
- [ ] `docs/IMPLEMENTATION_STATUS.md` updated; MANIFEST regenerated.
- [ ] No `UNKNOWN` converted to `PASS`/`FAIL`; no "exactly once" claim.
- [ ] No secrets in code, logs, reports, HTML, browser bundles, or source maps.
- [ ] PR template completed; supervisor independently re-ran the checks.

## 5. CI jobs

`.github/workflows/ci.yml` defines:

| Job | What it proves |
|---|---|
| `lint` | Ruff lint + formatting |
| `typecheck` | Mypy over `services`, `tests`, `packages` |
| `test` | Unit + protocol tests (no DB) |
| `integration` | PostgreSQL 17.6 service + Alembic + roles/seed + full `pytest -q` |
| `contract` | Static spec validation + MANIFEST integrity |
| `compose` | Base and provider-instance Compose config validation |
| `supply-chain` | SBOM/license snapshot + tracked-file secret scan |
| `node` | Prettier/ESLint, web build/tests and BFF e2e |
| `real-stack` | Full two-instance Compose stack + Playwright run |

Required checks for merge: all nine `ci.yml` jobs. CodeQL uses GitHub default setup
and is checked separately. Dependency review and an AI reviewer are **not currently
configured**, so they must not be claimed as blocking gates.

Local equivalents:

```powershell
.\scripts\ci.ps1
.\scripts\ci.ps1 -Integration
```

```bash
./scripts/ci.sh
./scripts/ci.sh --integration
```

## 6. Evidence discipline

- Tests must assert externally observable behavior; do not assert only that a mock was called.
- Every Gate evidence file states: commit, environment, exact commands, raw output path, checklist result, and limitations.
- When a gate's commit, command or raw artifact changes, update `_GATE_EVIDENCE/GATE_EVIDENCE.json` in the same change; `scripts/validate_specs.py` checks the schema, the commit reference, and each artifact's SHA-256.
- Report `UNKNOWN` and deferred items honestly. A partial Gate is marked PARTIAL, not DONE.
- Mutating evidence tables is forbidden; runtime negative tests must prove INSERT/SELECT-only grants.

## 7. GitHub safety

The user's machine has a cross-session GitHub guard. If a push/PR/comment is rate-limited:

- wait for the stated interval, aggregate operations, and retry with backoff;
- never rewrite commands to bypass the guard, split operations across sessions to evade it, or use alternate accounts;
- never use Actions as a proxy or for artificial traffic.
