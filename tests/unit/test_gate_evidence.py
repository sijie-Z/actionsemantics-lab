"""Gate-evidence schema, SHA-reference and commit-existence tests."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import gate_evidence

pytestmark = pytest.mark.unit

MANIFEST = ROOT / "_GATE_EVIDENCE/GATE_EVIDENCE.json"
SCHEMA = ROOT / "docs/04_api/gate-evidence.schema.json"


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _validate(manifest: dict) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(manifest)


def test_repository_manifest_passes() -> None:
    assert gate_evidence.check_gate_evidence(ROOT) == []


def test_schema_accepts_legacy_v1_and_v11() -> None:
    manifest = _manifest()
    manifest["schema_version"] = 1
    _validate(manifest)
    manifest["schema_version"] = 1.1
    _validate(manifest)


def test_schema_rejects_unknown_verification_level() -> None:
    manifest = _manifest()
    manifest["gates"][0]["verification_level"] = "TRUST_ME"
    with pytest.raises(ValidationError):
        _validate(manifest)


def test_full_sha_reference_is_required() -> None:
    commit = "5414a3a65b9ad7d1657fd61d9f8a121e018480ca"
    assert gate_evidence.full_sha_reference_error("Gate 0", commit, "x.md", commit) is None
    error = gate_evidence.full_sha_reference_error("Gate 0", commit, "x.md", "5414a3a")
    assert error is not None
    assert "full 40-character SHA" in error


def test_git_commit_existence_helper() -> None:
    scratch = ROOT / ".scratch"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gate-evidence-", dir=scratch) as directory:
        repo = Path(directory)
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, text=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "--allow-empty",
                "-m",
                "fixture",
            ],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        assert gate_evidence._git_available(repo) is True
        assert gate_evidence._git_commit_exists(repo, head) is True
        assert gate_evidence._git_commit_exists(repo, "0" * 40) is False

        empty = repo / "no-git"
        empty.mkdir()
        assert gate_evidence._git_available(empty) is False


def test_check_commits_reports_missing_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate_evidence, "_git_available", lambda root: True)
    monkeypatch.setattr(gate_evidence, "_git_commit_exists", lambda root, commit: False)

    errors = gate_evidence.check_gate_evidence(ROOT, check_commits=True)

    assert any("does not exist in the local repository" in error for error in errors)


def test_check_commits_without_git_warns(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(gate_evidence, "_git_available", lambda root: False)

    errors = gate_evidence.check_gate_evidence(ROOT, check_commits=True)

    assert not any("does not exist in the local repository" in error for error in errors)
    assert "no local git repository" in capsys.readouterr().out


def test_pass_still_requires_supervisor() -> None:
    manifest = _manifest()
    gate = manifest["gates"][0]
    gate["status"] = "PASS"
    gate["supervisor_verified"] = False
    gate.pop("supervisor_artifacts", None)

    with pytest.raises(ValidationError):
        _validate(manifest)
