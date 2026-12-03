# Development Pack Build Validation

**QA revision:** 2026-12-03 · Package 1.0.8

## Automated checks executed for this revision

The following static checks are executed by `python scripts/validate_specs.py` when its dependencies are installed (`PyYAML`, `jsonschema`, `referencing`, `lxml`, `Pillow`):

- Parse all JSON and YAML/YML files; reject duplicate YAML mapping keys.
- Validate all JSON Schemas against Draft 2020-12 meta-schema and validate canonical Contract, Scenario, Scenario Catalogue, Run Report and Run Event examples.
- Check JSONL event uniqueness, monotonic/contiguous sequence, Run ID and report-count consistency.
- Check OpenAPI 3.1 syntax, local references, root Bearer security, `/health` opt-out, required security scheme, API-origin parity, Scenario create/persisted-schema parity, and Run agent-profile override semantics.
- Check local relative Markdown links.
- Parse all SVG previews and verify PNG files can be opened.
- Check database schema/role grant invariants, Oracle column privilege boundaries, append-only table restrictions, absence of blanket sequence grants for the UUID-only baseline, local auth environment variables and protocol header/cancellation wording.
- Check Oracle baseline/final/delta report semantics and that ambiguous lifetime-only `effect_count` fields are not used as Run deltas.
- Check unique backlog task IDs and dependency references, risk ID uniqueness, canonical fault trigger names, fingerprint golden vectors and package-version consistency.
- Parse canonical Graphviz `.dot` files when Graphviz is installed.
- Verify `MANIFEST.sha256` with `--check-manifest`.

## Not executed / not claimed

- PostgreSQL DDL and role grants were not executed against a live PostgreSQL instance in this packaging environment (no `psql`/database service available). The actual LOGIN-role negative permission tests remain Gate 1 / Gate 6 work.
- Docker Compose was not started in this packaging environment (Docker CLI unavailable). The current `infra/compose.dev.yml` is explicitly a PostgreSQL bootstrap example, not a full app stack.
- MCP SDK v2.3.0, real SSE cancellation, HTTP proxy, SDK HeaderMismatch retry, and old/new protocol integration tests were not executed during document QA. Gate 0 must run them using pinned dependencies.
- Browser BFF auth/CSRF integration tests were not executed; the package now specifies the route contract and required tests, but implementation remains to be built.
- Third-party competitor repositories were not all re-cloned and executed during this packaging pass; the parity gate must record exact commit, license, commands and outputs.

A successful static specification check does not imply runtime correctness. This archive is a product/engineering specification and coding-agent handoff package, not a completed application.
