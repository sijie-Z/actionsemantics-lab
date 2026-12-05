"""Replay manifests are canonical, verifiable and tamper-evident locally."""

from __future__ import annotations

from typing import Any

import pytest

from services.api.replay_manifest import (
    build_replay_manifest,
    canonical_json,
    sha256_hex,
    verify_replay_manifest,
)

pytestmark = pytest.mark.unit


def _manifest(**overrides: object) -> dict[str, Any]:
    kwargs: dict[str, object] = {
        "source_run_id": "source-run",
        "source_scenario_id": "scenario",
        "source_seed": 11,
        "source_snapshot": {"scenario_hash": "a" * 64, "fault_plan": []},
        "replay_mode": "same_seed",
        "seed": 11,
        "resolved": {"target_ref": "target", "fault_plan": []},
        "restored": ["fault_plan", "target_ref"],
        "overridden": [],
    }
    kwargs.update(overrides)
    return build_replay_manifest(**kwargs)  # type: ignore[arg-type]


def test_manifest_roundtrips_and_verifies() -> None:
    manifest = _manifest()

    assert len(str(manifest["manifest_sha256"])) == 64
    assert manifest["source"]["seed"] == 11
    assert manifest["restored"] == ["fault_plan", "target_ref"]
    verify_replay_manifest(manifest)


def test_canonical_json_is_order_independent() -> None:
    assert canonical_json({"b": 2, "a": 1}) == canonical_json({"a": 1, "b": 2})
    assert canonical_json({"a": 1}) == '{"a":1}'


def test_digest_changes_with_source_configuration() -> None:
    first = _manifest()
    second = _manifest(source_snapshot={"scenario_hash": "a" * 64, "fault_plan": [{"id": "F"}]})

    assert first["source"]["config_sha256"] != second["source"]["config_sha256"]
    assert first["manifest_sha256"] != second["manifest_sha256"]


def test_tampering_with_the_resolved_configuration_is_detected() -> None:
    manifest = _manifest()
    manifest["replay"]["target_ref"] = "another-target"  # type: ignore[index]

    with pytest.raises(ValueError, match="digest does not match"):
        verify_replay_manifest(manifest)


def test_missing_digest_is_rejected() -> None:
    manifest = _manifest()
    del manifest["manifest_sha256"]

    with pytest.raises(ValueError, match="missing"):
        verify_replay_manifest(manifest)


def test_restored_and_overridden_fields_must_be_disjoint() -> None:
    with pytest.raises(ValueError, match="disjoint"):
        _manifest(restored=["seed", "fault_plan"], overridden=["seed"])


def test_sha256_hex_is_stable_for_nested_values() -> None:
    value = {"z": [1, {"b": 2, "a": 1}], "a": None}

    assert sha256_hex(value) == sha256_hex({"a": None, "z": [1, {"a": 1, "b": 2}]})
