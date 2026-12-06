"""Deterministic replay manifests.

A replay must be able to say exactly which source configuration it restored,
which values were overridden, and how the resulting configuration was derived.
The manifest is canonical JSON plus a SHA-256 digest over every field except the
digest itself. It is stored with the replay run's ``config_snapshot``; secrets
and provider credentials are never included.

Schema version 2 also seals the replay snapshot body: the manifest records a
``snapshot_sha256`` over every sibling field of ``config_snapshot`` except the
manifest itself. That makes an edit to e.g. ``sandbox`` or ``target_ref``
detectable on read, not just an edit to the manifest body.

Normal (non-replay) runs are sealed by ``snapshot_seal``: a canonical SHA-256
over the snapshot's other fields. Replay verifies that seal before trusting the
source snapshot and records whether the source carried one; legacy unsealed
runs remain replayable and are marked as unsealed in the manifest.

A manifest also records the replay chain (``chain.root_run_id`` and
``chain.depth``, capped by ``REPLAY_CHAIN_MAX_DEPTH``) and the target identity
(``target``: source/resolved refs and environment profiles, whether the target
was overridden, and whether the environment profile changed). ``snapshot_sealed``
is the explicit top-level copy of ``source.sealed`` for readers that should not
have to know the source section.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

REPLAY_MANIFEST_VERSION = 2
REPLAY_CHAIN_MAX_DEPTH = 3
CONFIG_SNAPSHOT_SEAL_KEY = "snapshot_seal"
CONFIG_SNAPSHOT_SEAL_VERSION = 1


def canonical_json(value: Any) -> str:
    """Stable compact JSON used for hashing (sorted keys, ASCII, no spaces)."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )


def sha256_hex(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _snapshot_body(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The persisted snapshot without the manifest that seals it."""
    return {key: value for key, value in snapshot.items() if key != "replay_manifest"}


def _config_snapshot_body(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The normal-run snapshot without its own seal."""
    return {key: value for key, value in snapshot.items() if key != CONFIG_SNAPSHOT_SEAL_KEY}


def seal_config_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a normal-run snapshot with a digest over all other fields.

    Calling this again replaces the previous seal, which is what run creation
    does after appending later operational metadata such as ``isolation``.
    """
    if "replay_manifest" in snapshot:
        raise TypeError("replay snapshots are sealed by their replay manifest")
    seal = {
        "schema_version": CONFIG_SNAPSHOT_SEAL_VERSION,
        "sha256": sha256_hex(_config_snapshot_body(snapshot)),
    }
    return {**snapshot, CONFIG_SNAPSHOT_SEAL_KEY: seal}


def verify_config_snapshot(snapshot: dict[str, Any]) -> None:
    """Raise unless the normal-run snapshot seal matches its content."""
    seal = snapshot.get(CONFIG_SNAPSHOT_SEAL_KEY)
    if not isinstance(seal, dict):
        raise TypeError("config snapshot seal is malformed")
    if seal.get("schema_version") != CONFIG_SNAPSHOT_SEAL_VERSION:
        raise ValueError("config snapshot seal has an unsupported schema version")
    recorded = seal.get("sha256")
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise ValueError("config snapshot seal is missing its sha256 digest")
    if sha256_hex(_config_snapshot_body(snapshot)) != recorded:
        raise ValueError("config snapshot seal digest does not match its content")


def verify_snapshot_integrity(snapshot: dict[str, Any]) -> bool:
    """Verify whichever seal is present and report whether the body was sealed.

    A schema v2 replay manifest seals sibling fields; a normal run carries
    ``snapshot_seal``. Legacy replay manifests (v1) and legacy normal snapshots
    have no body seal; their manifest digest (if any) is still checked and the
    return value is ``False`` so callers can record the weaker provenance.
    """
    if "replay_manifest" in snapshot and CONFIG_SNAPSHOT_SEAL_KEY in snapshot:
        raise ValueError("snapshot has both a replay manifest and a config snapshot seal")
    if "replay_manifest" in snapshot:
        manifest = snapshot.get("replay_manifest")
        if not isinstance(manifest, dict):
            raise TypeError("replay snapshot manifest is malformed")
        if manifest.get("snapshot_sha256") is None:
            verify_replay_manifest(manifest)
            return False
        verify_replay_snapshot(snapshot)
        return True
    if CONFIG_SNAPSHOT_SEAL_KEY not in snapshot:
        return False
    verify_config_snapshot(snapshot)
    return True


def next_replay_chain(source_snapshot: dict[str, Any], source_run_id: str) -> dict[str, Any]:
    """Return the replay chain entry for a replay of ``source_snapshot``.

    A source run without ``replay_chain`` is the root of a new chain. A source
    that is itself a replay continues its chain; legacy replay snapshots created
    before chain metadata existed also start a new chain at depth 1. Malformed
    chain metadata and chains deeper than ``REPLAY_CHAIN_MAX_DEPTH`` raise
    ``ValueError`` so the caller can fail closed.
    """
    recorded = source_snapshot.get("replay_chain")
    if recorded is None:
        return {"root_run_id": source_run_id, "depth": 1}
    if (
        not isinstance(recorded, dict)
        or not isinstance(recorded.get("root_run_id"), str)
        or not recorded["root_run_id"]
        or not isinstance(recorded.get("depth"), int)
        or isinstance(recorded.get("depth"), bool)
        or not 1 <= recorded["depth"] <= REPLAY_CHAIN_MAX_DEPTH
    ):
        raise ValueError("source run has an invalid replay chain")
    depth = recorded["depth"] + 1
    if depth > REPLAY_CHAIN_MAX_DEPTH:
        raise ValueError("replay chain depth limit exceeded")
    return {"root_run_id": recorded["root_run_id"], "depth": depth}


def build_replay_manifest(
    *,
    source_run_id: str,
    source_scenario_id: str,
    source_seed: int,
    source_snapshot: dict[str, Any],
    source_sealed: bool = False,
    replay_mode: str,
    seed: int,
    resolved: dict[str, Any],
    restored: list[str],
    overridden: list[str],
    snapshot: dict[str, Any],
    fallbacks: list[str] | None = None,
    chain: dict[str, Any] | None = None,
    target: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the replay manifest and attach its digests.

    ``resolved`` is the exact configuration the replay will execute; ``snapshot``
    is the replay ``config_snapshot`` before the manifest is attached. Callers
    must pass only JSON-serializable, non-secret values.
    """
    overlap = set(restored) & set(overridden)
    if overlap:
        raise ValueError(
            "restored and overridden replay fields must be disjoint: " + ", ".join(sorted(overlap))
        )
    manifest: dict[str, Any] = {
        "schema_version": REPLAY_MANIFEST_VERSION,
        "source": {
            "run_id": source_run_id,
            "scenario_id": source_scenario_id,
            "scenario_hash": source_snapshot.get("scenario_hash"),
            "seed": source_seed,
            "config_sha256": sha256_hex(source_snapshot),
            "sealed": bool(source_sealed),
        },
        "replay": {
            **resolved,
            "replay_mode": replay_mode,
            "seed": seed,
        },
        "restored": sorted(set(restored)),
        "overridden": sorted(set(overridden)),
        "snapshot_sha256": sha256_hex(_snapshot_body(snapshot)),
    }
    if fallbacks:
        manifest["fallbacks"] = sorted(set(fallbacks))
    if chain is not None:
        manifest["chain"] = dict(chain)
    if target is not None:
        manifest["target"] = dict(target)
    manifest["snapshot_sealed"] = bool(source_sealed)
    manifest["manifest_sha256"] = sha256_hex(manifest)
    return manifest


def seal_replay_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``snapshot`` with its manifest resealed.

    Used when operational metadata (for example ``isolation``) is appended after
    the manifest was first built. The replay configuration itself is unchanged.
    """
    manifest = snapshot.get("replay_manifest")
    if not isinstance(manifest, dict):
        raise TypeError("snapshot has no replay manifest")
    sealed_manifest = {
        key: value
        for key, value in manifest.items()
        if key not in {"snapshot_sha256", "manifest_sha256"}
    }
    sealed_manifest["snapshot_sha256"] = sha256_hex(_snapshot_body(snapshot))
    sealed_manifest["manifest_sha256"] = sha256_hex(sealed_manifest)
    return {**snapshot, "replay_manifest": sealed_manifest}


def verify_replay_manifest(manifest: dict[str, Any]) -> None:
    """Raise ``ValueError`` unless the manifest digest matches its content."""
    recorded = manifest.get("manifest_sha256")
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise ValueError("replay manifest is missing its sha256 digest")
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    if sha256_hex(body) != recorded:
        raise ValueError("replay manifest digest does not match its content")


def verify_replay_snapshot(snapshot: dict[str, Any]) -> None:
    """Verify the manifest and, for schema version 2, the sealed snapshot body.

    Manifests created before schema version 2 have no ``snapshot_sha256``; their
    manifest body is still verified, but sibling snapshot fields were not sealed
    and remain outside this check.
    """
    manifest = snapshot.get("replay_manifest")
    if not isinstance(manifest, dict):
        raise TypeError("replay snapshot is missing its manifest")
    verify_replay_manifest(manifest)
    recorded = manifest.get("snapshot_sha256")
    if recorded is None:
        return
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise ValueError("replay manifest has an invalid snapshot sha256 digest")
    if sha256_hex(_snapshot_body(snapshot)) != recorded:
        raise ValueError("replay snapshot digest does not match its content")
