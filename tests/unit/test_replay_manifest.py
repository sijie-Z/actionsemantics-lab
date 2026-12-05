"""Replay manifests are canonical, verifiable and tamper-evident locally."""

from __future__ import annotations

from typing import Any

import pytest

from services.api.replay_manifest import (
    build_replay_manifest,
    canonical_json,
    seal_replay_snapshot,
    sha256_hex,
    verify_replay_manifest,
    verify_replay_snapshot,
)

pytestmark = pytest.mark.unit


def _snapshot() -> dict[str, Any]:
    return {
        "scenario_hash": "a" * 64,
        "sandbox": {"refund_case_id": "CASE-1"},
        "fault_plan": [],
    }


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
        "snapshot": _snapshot(),
    }
    kwargs.update(overrides)
    return build_replay_manifest(**kwargs)  # type: ignore[arg-type]


def _sealed_snapshot() -> dict[str, Any]:
    snapshot = _snapshot()
    return {**snapshot, "replay_manifest": _manifest(snapshot=snapshot)}


def test_manifest_roundtrips_and_verifies() -> None:
    manifest = _manifest()

    assert len(str(manifest["manifest_sha256"])) == 64
    assert len(str(manifest["snapshot_sha256"])) == 64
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


def test_tampering_with_the_manifest_is_detected() -> None:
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


def test_replay_snapshot_body_is_sealed() -> None:
    snapshot = _sealed_snapshot()

    verify_replay_snapshot(snapshot)
    assert len(str(snapshot["replay_manifest"]["snapshot_sha256"])) == 64


def test_tampering_with_a_sibling_snapshot_field_is_detected() -> None:
    snapshot = _sealed_snapshot()
    snapshot["sandbox"] = {"refund_case_id": "TAMPERED"}

    with pytest.raises(ValueError, match="snapshot digest"):
        verify_replay_snapshot(snapshot)


def test_reseal_covers_metadata_appended_after_manifest_build() -> None:
    snapshot = _sealed_snapshot()
    original_digest = snapshot["replay_manifest"]["manifest_sha256"]
    snapshot["isolation"] = {"profile": "database", "database": "asl_run_test"}

    with pytest.raises(ValueError, match="snapshot digest"):
        verify_replay_snapshot(snapshot)

    resealed = seal_replay_snapshot(snapshot)
    verify_replay_snapshot(resealed)
    assert resealed["replay_manifest"]["manifest_sha256"] != original_digest


def test_legacy_manifest_without_snapshot_digest_still_verifies_its_body() -> None:
    snapshot = _sealed_snapshot()
    manifest = dict(snapshot["replay_manifest"])
    del manifest["snapshot_sha256"]
    del manifest["manifest_sha256"]
    manifest["manifest_sha256"] = sha256_hex(manifest)
    snapshot["replay_manifest"] = manifest
    snapshot["sandbox"] = {"refund_case_id": "NOT_SEALED_IN_LEGACY"}

    verify_replay_snapshot(snapshot)


def test_replay_snapshot_requires_a_manifest() -> None:
    with pytest.raises(TypeError, match="missing its manifest"):
        verify_replay_snapshot(_snapshot())


def test_legacy_fallbacks_are_recorded() -> None:
    manifest = _manifest(fallbacks=["initial_state", "expected_contract"])

    assert manifest["fallbacks"] == ["expected_contract", "initial_state"]


def test_manifest_without_fallbacks_does_not_add_the_key() -> None:
    assert "fallbacks" not in _manifest()
