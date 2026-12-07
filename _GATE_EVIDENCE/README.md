# Evidence artifacts

Files under `raw/` and dated `*.md` files are point-in-time snapshots captured at
the commit or PR named inside them. They are not live CI status.

`GATE_EVIDENCE.json` is the machine-checked index: per gate it records status,
commit, commands, exit codes, artifact paths and SHA-256. It is validated by
`scripts/validate_specs.py`; a `PASS` requires `supervisor_verified` and clean
commands. Gate 0, Gate 1, Gate 2, Gate 3, Gate 4, Gate 5 and Gate 6 are `PASS` on
the strength of fresh-context reviewers' isolated-clone re-runs with hashed
artifacts (`f48ad90`, `71bc714`, `33ef06b`, `18b94f1`, `0e2b195`, `e311e68` and
`7a09cd2` respectively); Gate 7 is `PARTIAL` with executor-only evidence.
Gate 1 post-PASS hardening (expanded Oracle DML denial matrix, Agent/Proxy
process-start import, Oracle HTTP real-effect test) is recorded separately in
`gate1_hardening.md`; it does not extend the signed `71bc714` PASS.

Current verification is the GitHub Actions `ci.yml` run on the branch/PR and the
latest full-suite result recorded in `docs/IMPLEMENTATION_STATUS.md`. Historical
`raw/github_ci.txt` covers PR #2 only (seven jobs); post-RC PRs through #60 are
tracked in issue #33.
