"""Gate-evidence validation shared by the spec validator and its tests.

This module deliberately avoids the heavy documentation dependencies
(lxml/Pillow) so unit tests can import it without the validation-only
requirements. It verifies the manifest schema, evidence references, artifact
hashes, supervisor preconditions and, when asked, local commit existence.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "docs" / "04_api"

GATE_EVIDENCE_FILES = {
    "Gate 0": "_GATE_EVIDENCE/gate0_protocol.md",
    "Gate 1": "_GATE_EVIDENCE/gate1_db_oracle.md",
    "Gate 2": "_GATE_EVIDENCE/gate2_faults.md",
    "Gate 3": "_GATE_EVIDENCE/gate3_contract.md",
    "Gate 4": "_GATE_EVIDENCE/gate4_causal.md",
    "Gate 5": "_GATE_EVIDENCE/gate5_e2e.md",
    "Gate 6": "_GATE_EVIDENCE/gate6_security.md",
    "Gate 7": "_GATE_EVIDENCE/gate7_parity.md",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def full_sha_reference_error(
    label: str, commit: str, evidence_md: str, evidence_text: str
) -> str | None:
    """Return an error when the evidence does not cite the full 40-character SHA."""
    if commit and commit not in evidence_text:
        return (
            f"{label}: commit {commit} is not referenced with its full "
            f"40-character SHA in {evidence_md}"
        )
    return None


def _git_available(root: Path) -> bool:
    probe = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0:
        return False
    return Path(probe.stdout.strip()).resolve() == root.resolve()


def _git_commit_exists(root: Path, commit: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(root), "cat-file", "-e", f"{commit}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def check_gate_evidence(root: Path = ROOT, *, check_commits: bool = False) -> list[str]:
    """Validate the gate evidence manifest against schemas, bytes and claims.

    A PASS is only accepted when an independent supervisor re-run is recorded,
    every command exited 0, and every referenced artifact exists with the stated
    SHA-256. Executor-only evidence stays PARTIAL/UNVERIFIED. Commit references
    must use the full 40-character SHA. ``check_commits`` additionally verifies
    that each recorded commit exists in the local git repository; without git it
    prints a warning and does not fail (the package is also zip-distributed).
    """
    errors: list[str] = []
    manifest_path = root / "_GATE_EVIDENCE" / "GATE_EVIDENCE.json"
    schema_path = root / "docs" / "04_api" / "gate-evidence.schema.json"
    if not manifest_path.exists():
        return ["_GATE_EVIDENCE/GATE_EVIDENCE.json is missing"]
    if not schema_path.exists():
        return ["docs/04_api/gate-evidence.schema.json is missing"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(manifest)
    except Exception as exc:
        return [f"Gate evidence manifest is invalid: {exc}"]

    gates = manifest.get("gates", [])
    expected_gates = [f"Gate {index}" for index in range(8)]
    actual_gates = [gate.get("gate") for gate in gates]
    if actual_gates != expected_gates:
        errors.append(
            f"Gate evidence must contain exactly Gate 0..Gate 7 in order; found {actual_gates}"
        )

    gate_map_path = root / "docs" / "05_plan" / "GATE_MAP.md"
    gate_map_text = gate_map_path.read_text(encoding="utf-8") if gate_map_path.is_file() else ""

    def check_artifact(label: str, artifact: str, digest: str) -> None:
        artifact_path = (root / artifact).resolve()
        try:
            artifact_path.relative_to(root.resolve())
        except ValueError:
            errors.append(f"{label}: artifact escapes the package: {artifact}")
            return
        if not artifact_path.is_file():
            errors.append(f"{label}: artifact does not exist: {artifact}")
            return
        if _sha256(artifact_path) != digest:
            errors.append(f"{label}: artifact sha256 does not match: {artifact}")

    commit_refs: list[tuple[str, str]] = []
    for gate in gates:
        label = gate.get("gate", "<unknown>")
        evidence_md = gate.get("evidence_md", "")
        expected_evidence = GATE_EVIDENCE_FILES.get(label)
        if expected_evidence is None or evidence_md != expected_evidence:
            errors.append(
                f"{label}: evidence file must be the gate's canonical path "
                f"{expected_evidence!r}, found {evidence_md!r}"
            )
        evidence_path = root / evidence_md
        if not evidence_path.is_file():
            errors.append(f"{label}: evidence file does not exist: {evidence_md}")
            evidence_text = ""
        else:
            evidence_text = evidence_path.read_text(encoding="utf-8")
            if evidence_md not in gate_map_text:
                errors.append(f"{label}: evidence file is not referenced by GATE_MAP.md")

        commit = str(gate.get("commit", ""))
        if commit:
            commit_refs.append((label, commit))
            reference_error = full_sha_reference_error(label, commit, evidence_md, evidence_text)
            if reference_error:
                errors.append(reference_error)

        for command in gate.get("commands", []):
            check_artifact(label, command.get("artifact", ""), command.get("sha256", ""))

        if gate.get("status") == "PASS":
            if not gate.get("supervisor_verified"):
                errors.append(f"{label}: PASS requires supervisor_verified=true")
            supervisor_artifacts = gate.get("supervisor_artifacts") or []
            if not supervisor_artifacts:
                errors.append(
                    f"{label}: PASS requires at least one hashed supervisor re-run artifact"
                )
            for artifact in supervisor_artifacts:
                check_artifact(
                    f"{label} supervisor",
                    artifact.get("artifact", ""),
                    artifact.get("sha256", ""),
                )
            if not gate.get("commands"):
                errors.append(f"{label}: PASS requires at least one command")
            for command in gate.get("commands", []):
                if command.get("exit_code") != 0:
                    errors.append(f"{label}: PASS requires exit_code 0 for every command")
            lowered = evidence_text.lower()
            for marker in (
                "not claimed as verified",
                "supervisor re-run is required",
                "not attached",
            ):
                if marker in lowered:
                    errors.append(f"{label}: PASS conflicts with evidence text marker {marker!r}")
                    break

    for record in manifest.get("delivery_ci", []):
        pull_request = record.get("pull_request")
        if record.get("jobs_passed", 0) > record.get("jobs_total", 0):
            errors.append(f"PR #{pull_request}: jobs_passed exceeds jobs_total")
        artifact = record.get("artifact", "")
        artifact_path = (root / artifact).resolve()
        try:
            artifact_path.relative_to(root.resolve())
        except ValueError:
            errors.append(f"PR #{pull_request}: CI artifact escapes the package: {artifact}")
            continue
        if not artifact_path.is_file():
            errors.append(f"PR #{pull_request}: CI artifact does not exist: {artifact}")
            continue
        if _sha256(artifact_path) != record.get("sha256"):
            errors.append(f"PR #{pull_request}: CI artifact sha256 does not match")
        merge_commit = str(record.get("merge_commit", ""))
        if merge_commit:
            commit_refs.append((f"PR #{pull_request}", merge_commit))
        if artifact_path.suffix.lower() in {".txt", ".md", ".json", ".jsonl", ".csv", ".log"}:
            artifact_text = artifact_path.read_text(encoding="utf-8")
            if merge_commit and merge_commit not in artifact_text:
                errors.append(
                    f"PR #{pull_request}: merge commit is not recorded with its full "
                    "40-character SHA in the CI artifact"
                )

    if check_commits and commit_refs:
        if not _git_available(root):
            print("WARN commit existence checks skipped: no local git repository")
        else:
            for label, commit in commit_refs:
                if not _git_commit_exists(root, commit):
                    errors.append(
                        f"{label}: commit {commit} does not exist in the local repository"
                    )

    if not errors:
        print(
            f"PASS gate evidence: {len(gates)} gates, schema and artifact hashes checked"
            + (", commit existence checked" if check_commits else "")
        )
    return errors
