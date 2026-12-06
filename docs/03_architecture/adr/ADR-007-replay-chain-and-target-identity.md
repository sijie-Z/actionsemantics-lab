# ADR-007: Replay Chains, Target Identity, and Sealed-Source Enforcement

- Status: Accepted
- Date: 2026-12-06

## Decision

### Replay chains

A replay snapshot records `replay_chain`:

```json
{"replay_chain": {"root_run_id": "<run uuid>", "depth": 1}}
```

The replay manifest records the same object under `chain`. A source run without
`replay_chain` starts a new chain at depth 1. A source that is itself a replay
continues its chain with `depth + 1`. Chains deeper than
`REPLAY_CHAIN_MAX_DEPTH` (3) are rejected with 409; malformed chain metadata is
rejected with 409 as well.

Replay snapshots created before this decision carry no chain metadata. They are
treated as the root of a new chain (depth 1) when replayed, because the true
history cannot be reconstructed from the snapshot.

### Target identity and environment changes

Normal run snapshots record `target_environment_profile`. A replay manifest
records a `target` object:

```json
{
  "overridden": false,
  "source_ref": "<target uuid>",
  "source_environment_profile": "local",
  "resolved_ref": "<target uuid>",
  "resolved_environment_profile": "local",
  "environment_changed": false
}
```

`environment_changed` is true only when the request overrides the target and
the resolved profile differs from the source profile. If the source snapshot
predates `target_environment_profile`, the source profile is read from the
current target record; if that target no longer exists, the profile is
`UNKNOWN` and an override that cannot be shown to be same-profile is reported
as `environment_changed: true`.

### Sealed-source enforcement

The replay manifest carries a top-level `snapshot_sealed` boolean (the explicit
copy of `source.sealed`). By default, legacy unsealed sources remain replayable
and are marked `snapshot_sealed: false`. Setting
`ASL_REQUIRE_SEALED_REPLAY=1` makes the API reject an unsealed source with 409
before any run is created.

## Rationale

Replay-of-replay is a legitimate experiment (for example, replaying a modified
seed and then replaying the result again), but an unbounded chain hides how far
a configuration is from the original and makes provenance hard to audit.
Recording the root and depth and capping the depth keeps chained experiments
usable while bounding the evidence chain.

A target override can silently change the environment profile (`local` versus
`docker_compose`), which changes networking, persistence and component layout.
The manifest therefore records both profiles and an explicit
`environment_changed` flag instead of only marking `target_ref` as overridden.

Legacy v1 replay manifests and pre-seal normal snapshots cannot prove their
body was not edited. The default stays permissive so old local runs are not
stranded; operators who need the stronger guarantee enable the strict switch
and accept that legacy runs become unreplayable.

## Consequences

- A chain that starts from a pre-chain replay snapshot restarts at depth 1; the
  manifest cannot claim a deeper history it does not know.
- `environment_changed` may be true for an override that actually stays in the
  same profile when the source profile is `UNKNOWN`; this fails safe rather
  than claiming the environment is unchanged.
- The strict switch is opt-in and evaluated per request; it does not migrate or
  re-seal existing snapshots.
- `snapshot_sealed` duplicates `source.sealed` for consumers that should not
  have to parse the source section; both are covered by the manifest digest.
