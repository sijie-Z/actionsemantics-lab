# ADR-006: Normal Run Configuration Snapshots Are Sealed at Creation

- Status: Accepted
- Date: 2026-12-06

## Decision

Every normal (non-replay) run stores its `config_snapshot` with a
`snapshot_seal`:

```json
{"snapshot_seal": {"schema_version": 1, "sha256": "<canonical digest>"}}
```

The digest is SHA-256 over canonical JSON of every sibling field. If isolation
metadata is appended after the run row is created, the snapshot is resealed
before it is persisted.

`GET /runs/{id}` verifies whichever seal is present: the replay manifest for a
replay run, or `snapshot_seal` for a normal run. A mismatch returns 500. Replay
verifies the source snapshot before restoring it and returns 409 on mismatch;
the replay manifest records `source.sealed: true` only after a full body seal
verified.

Legacy snapshots with no seal remain replayable so existing runs are not
stranded. The manifest records `source.sealed: false` for them, and `GET`
returns them unchanged.

## Rationale

The replay manifest previously recorded only a hash of the source snapshot.
That proved which bytes the replay read, but not that those bytes were the ones
written when the source run was created: `control.runs.config_snapshot` is an
ordinary mutable JSONB column. Sealing makes edits to the trust anchor
detectable on read and before replay.

A replay manifest already seals a replay snapshot body, so replay runs do not
also carry `snapshot_seal`; a snapshot with both is rejected as ambiguous.

## Consequences

- The seal is tamper-evident, not tamper-proof. The digest is unkeyed: an actor
  with database write access can edit the snapshot and recompute
  `snapshot_seal` (or recompute the replay manifest digests). The seal detects
  accidental or partial edits, not a determined writer.
- An actor can also delete `snapshot_seal`; the replay then treats the run as
  legacy and records `source.sealed: false`. The downgrade is visible in the
  manifest, but it cannot be distinguished from a genuinely old run without an
  external provenance anchor. Cryptographic attestation is separate work.
- Snapshots created before this decision have no seal and are marked unsealed
  when replayed. No migration re-seals them, because a seal written today
  cannot prove the snapshot was not edited earlier.
- Verification is canonical-JSON based, so JSONB key order does not matter.
