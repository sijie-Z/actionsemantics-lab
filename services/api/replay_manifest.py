"""Deterministic replay manifests.

A replay must be able to say exactly which source configuration it restored,
which values were overridden, and how the resulting configuration was derived.
The manifest is canonical JSON plus a SHA-256 digest over every field except the
digest itself. It is stored with the replay run's ``config_snapshot``; secrets
and provider credentials are never included.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

REPLAY_MANIFEST_VERSION = 1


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


def build_replay_manifest(
    *,
    source_run_id: str,
    source_scenario_id: str,
    source_seed: int,
    source_snapshot: dict[str, Any],
    replay_mode: str,
    seed: int,
    resolved: dict[str, Any],
    restored: list[str],
    overridden: list[str],
) -> dict[str, Any]:
    """Build the replay manifest and attach its digest.

    ``resolved`` is the exact configuration the replay will execute; callers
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
        },
        "replay": {
            **resolved,
            "replay_mode": replay_mode,
            "seed": seed,
        },
        "restored": sorted(set(restored)),
        "overridden": sorted(set(overridden)),
    }
    manifest["manifest_sha256"] = sha256_hex(manifest)
    return manifest


def verify_replay_manifest(manifest: dict[str, Any]) -> None:
    """Raise ``ValueError`` unless the manifest digest matches its content."""
    recorded = manifest.get("manifest_sha256")
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise ValueError("replay manifest is missing its sha256 digest")
    body = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    if sha256_hex(body) != recorded:
        raise ValueError("replay manifest digest does not match its content")
