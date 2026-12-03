# License Decision — Pending (target: Apache-2.0 on publication)

**Freeze decision (2026-12-03):** develop privately first; when the repository is published, use **Apache-2.0** unless the owner's employer/education constraints require a different license. This is a target, not a current license: no `LICENSE` file exists yet.

No software license is selected in this development pack. The package is a private implementation handoff and contains specifications, schemas, sample SQL, and diagrams; do not assume all third-party references or project names can be redistributed as source code.

Before publishing the repository:

1. Decide whether the project is intended to be open source.
2. If open source, evaluate Apache-2.0 or MIT with the user's preferences and any employer/education constraints.
3. Audit every dependency and reused code fragment.
4. Add `LICENSE`, `NOTICE` if needed, third-party attribution and SPDX SBOM.
5. Do not copy code from Agent Effects Testkit, CATT, MCP Failure Lab or other competitors merely because they are open source. Reuse only through clearly licensed code with compatible license terms; default to implementing against published protocol/spec APIs.
