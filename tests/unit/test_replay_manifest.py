"""Replay manifests are canonical, verifiable and tamper-evident locally."""

from __future__ import annotations

from typing import Any

import pytest

from services.api.replay_manifest import (
    CONFIG_SNAPSHOT_SEAL_KEY,
    REPLAY_CHAIN_MAX_DEPTH,
    build_replay_manifest,
    canonical_json,
    next_replay_chain,
    seal_config_snapshot,
    seal_replay_snapshot,
    sha256_hex,
    verify_config_snapshot,
    verify_replay_manifest,
    verify_replay_snapshot,
    verify_snapshot_integrity,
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


def test_source_seal_status_is_recorded() -> None:
    assert _manifest()["source"]["sealed"] is False
    assert _manifest(source_sealed=True)["source"]["sealed"] is True


def test_manifest_records_chain_target_and_explicit_seal_flag() -> None:
    chain = {"root_run_id": "root-run", "depth": 2}
    target = {
        "overridden": True,
        "source_ref": "target-a",
        "source_environment_profile": "docker_compose",
        "resolved_ref": "target-b",
        "resolved_environment_profile": "local",
        "environment_changed": True,
    }

    manifest = _manifest(chain=chain, target=target, source_sealed=False)

    assert manifest["chain"] == chain
    assert manifest["target"] == target
    assert manifest["snapshot_sealed"] is False
    verify_replay_manifest(manifest)
    assert _manifest(source_sealed=True)["snapshot_sealed"] is True


def test_next_replay_chain_starts_continues_and_caps() -> None:
    assert next_replay_chain({"scenario_hash": "a" * 64}, "root-run") == {
        "root_run_id": "root-run",
        "depth": 1,
    }
    assert next_replay_chain(
        {"replay_chain": {"root_run_id": "root-run", "depth": 1}}, "child-run"
    ) == {"root_run_id": "root-run", "depth": 2}
    with pytest.raises(ValueError, match="depth limit"):
        next_replay_chain(
            {"replay_chain": {"root_run_id": "root-run", "depth": REPLAY_CHAIN_MAX_DEPTH}},
            "child-run",
        )


@pytest.mark.parametrize(
    "chain",
    [
        "not-a-dict",
        {"root_run_id": "", "depth": 1},
        {"root_run_id": "root-run", "depth": True},
        {"root_run_id": "root-run", "depth": 0},
        {"depth": 1},
    ],
)
def test_next_replay_chain_rejects_malformed_metadata(chain: object) -> None:
    with pytest.raises(ValueError, match="invalid replay chain"):
        next_replay_chain({"replay_chain": chain}, "child-run")


def test_config_snapshot_seal_roundtrips_and_detects_tampering() -> None:
    snapshot = {"scenario_hash": "a" * 64, "fault_plan": [], "max_duration_seconds": 180}
    sealed = seal_config_snapshot(snapshot)

    assert sealed[CONFIG_SNAPSHOT_SEAL_KEY]["schema_version"] == 1
    assert len(str(sealed[CONFIG_SNAPSHOT_SEAL_KEY]["sha256"])) == 64
    verify_config_snapshot(sealed)
    assert verify_snapshot_integrity(sealed) is True

    sealed["max_duration_seconds"] = 1
    with pytest.raises(ValueError, match="seal digest"):
        verify_config_snapshot(sealed)
    with pytest.raises(ValueError, match="seal digest"):
        verify_snapshot_integrity(sealed)


def test_config_snapshot_seal_covers_metadata_appended_later() -> None:
    sealed = seal_config_snapshot({"scenario_hash": "a" * 64, "fault_plan": []})
    original_digest = sealed[CONFIG_SNAPSHOT_SEAL_KEY]["sha256"]
    sealed["isolation"] = {"profile": "database", "database": "asl_run_test"}

    with pytest.raises(ValueError, match="seal digest"):
        verify_snapshot_integrity(sealed)

    resealed = seal_config_snapshot(sealed)
    verify_snapshot_integrity(resealed)
    assert resealed[CONFIG_SNAPSHOT_SEAL_KEY]["sha256"] != original_digest


def test_malformed_config_snapshot_seal_fails_closed() -> None:
    with pytest.raises(TypeError, match="malformed"):
        verify_snapshot_integrity({CONFIG_SNAPSHOT_SEAL_KEY: "not-a-seal"})

    with pytest.raises(ValueError, match="unsupported schema version"):
        verify_snapshot_integrity(
            {CONFIG_SNAPSHOT_SEAL_KEY: {"schema_version": 99, "sha256": "0" * 64}}
        )

    with pytest.raises(ValueError, match="missing its sha256"):
        verify_snapshot_integrity({CONFIG_SNAPSHOT_SEAL_KEY: {"schema_version": 1}})


def test_a_snapshot_cannot_carry_both_seals() -> None:
    snapshot = _sealed_snapshot()
    snapshot[CONFIG_SNAPSHOT_SEAL_KEY] = {"schema_version": 1, "sha256": "0" * 64}

    with pytest.raises(ValueError, match="both a replay manifest"):
        verify_snapshot_integrity(snapshot)


def test_replay_cannot_seal_a_config_snapshot() -> None:
    with pytest.raises(TypeError, match="sealed by their replay manifest"):
        seal_config_snapshot(_sealed_snapshot())


def test_legacy_snapshot_without_a_seal_is_reported_unsealed() -> None:
    assert verify_snapshot_integrity(_snapshot()) is False


def test_replay_snapshot_reports_a_sealed_body() -> None:
    assert verify_snapshot_integrity(_sealed_snapshot()) is True


def test_legacy_replay_manifest_reports_an_unsealed_body() -> None:
    snapshot = _sealed_snapshot()
    manifest = dict(snapshot["replay_manifest"])
    del manifest["snapshot_sha256"]
    del manifest["manifest_sha256"]
    manifest["manifest_sha256"] = sha256_hex(manifest)
    snapshot["replay_manifest"] = manifest

    assert verify_snapshot_integrity(snapshot) is False
