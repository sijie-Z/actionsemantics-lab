# Evidence artifacts

Files under `raw/` and dated `*.md` files are point-in-time snapshots captured at
the commit or PR named inside them. They are not live CI status.

`GATE_EVIDENCE.json` is the machine-checked index: per gate it records status,
commit, commands, exit codes, artifact paths and SHA-256. It is validated by
`scripts/validate_specs.py`; a `PASS` requires `supervisor_verified` and clean
commands. Because no supervisor re-run artifact is attached, Gate 0 is
`UNVERIFIED` and Gates 1–7 are `PARTIAL`.

Current verification is the GitHub Actions `ci.yml` run on the branch/PR and the
latest full-suite result recorded in `docs/IMPLEMENTATION_STATUS.md`. Historical
`raw/github_ci.txt` covers PR #2 only (seven jobs); post-RC PRs through #60 are
tracked in issue #33.
