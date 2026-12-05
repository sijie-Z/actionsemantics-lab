#!/usr/bin/env python3
"""Static QA for the ActionSemantics Lab specification package.

This validates documentation artifacts and contracts only. It does not execute
PostgreSQL, Docker, MCP SDK, browser, or LLM integration tests.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import json
import re
import sys
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote

import yaml
import jsonschema
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from lxml import etree
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "docs" / "04_api"


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that fails instead of silently accepting duplicate YAML keys."""


def _construct_mapping(loader: UniqueKeyLoader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                "found an unhashable key", key_node.start_mark
            ) from exc
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping", node.start_mark,
                f"duplicate key {key!r}", key_node.start_mark
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)


def load_yaml(path: Path):
    return yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# Generated or dependency directories that are not part of the package contents.
# The pack is docs-only, but an implementation checkout installs Python/Node
# dependencies and caches inside the repo; static validation must ignore them.
IGNORED_FILE_SUFFIXES = (".tsbuildinfo",)


IGNORED_DIR_PARTS = frozenset(
    {
        ".git",
        ".venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".scratch",
        "htmlcov",
        ".next",
        "dist",
        "build",
        "artifacts",
        "local-data",
        "worktrees",
    }
)


def all_files() -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [name for name in dirnames if name not in IGNORED_DIR_PARTS]
        for name in filenames:
            if name.endswith(IGNORED_FILE_SUFFIXES):
                continue
            path = Path(dirpath) / name
            # Next.js 16 generates apps/web/AGENTS.md for its own dev tooling;
            # it is not a tracked package artifact and must not enter the
            # release manifest depending on whether a dev server ran locally.
            if path.relative_to(ROOT).as_posix() == "apps/web/AGENTS.md":
                continue
            if path.is_file():
                files.append(path)
    return sorted(files, key=lambda p: p.relative_to(ROOT).as_posix())


def build_registry(schemas: dict[str, dict]) -> Registry:
    registry = Registry()
    for schema in schemas.values():
        uri = schema.get("$id")
        if uri:
            registry = registry.with_resource(uri, Resource.from_contents(schema))
    return registry


def validate_json_schema_example(schema: dict, value, registry: Registry, label: str) -> None:
    Draft202012Validator(schema, registry=registry, format_checker=FormatChecker()).validate(value)
    print(f"PASS schema example: {label}")


def check_markdown_links(md_files: list[Path]) -> list[str]:
    errors: list[str] = []
    pattern = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    for md in md_files:
        text = md.read_text(encoding="utf-8")
        for raw in pattern.findall(text):
            target = raw.strip().split()[0].strip("<>")
            if not target or target.startswith(("https://", "http://", "mailto:", "tel:", "data:")):
                continue
            if target.startswith("#"):
                continue
            path_part = unquote(target.split("#", 1)[0])
            if not path_part:
                continue
            candidate = (md.parent / path_part).resolve()
            try:
                candidate.relative_to(ROOT.resolve())
            except ValueError:
                errors.append(f"{md.relative_to(ROOT)}: link escapes package: {target}")
                continue
            if not candidate.exists():
                errors.append(f"{md.relative_to(ROOT)}: missing local link: {target}")
    return errors


def check_openapi_refs(openapi: dict, path: Path) -> list[str]:
    """Validate local file refs and JSON Pointer fragments used by OpenAPI 3.1."""
    errors: list[str] = []

    def resolve_pointer(document, fragment: str):
        if not fragment:
            return document
        if not fragment.startswith("/"):
            raise KeyError(f"unsupported local reference fragment #{fragment}")
        current = document
        for token in fragment.lstrip("/").split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(current, list):
                current = current[int(token)]
            else:
                current = current[token]
        return current

    def walk(obj, pointer="$" ):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "$ref" and isinstance(v, str):
                    if v.startswith(("#", "https://", "http://")):
                        if v.startswith("#"):
                            try:
                                resolve_pointer(openapi, v[1:])
                            except Exception as exc:
                                errors.append(f"OpenAPI unresolved internal $ref at {pointer}: {v} ({exc})")
                        continue
                    ref_path, _, fragment = v.partition("#")
                    resolved = (path.parent / unquote(ref_path)).resolve()
                    try:
                        resolved.relative_to(ROOT.resolve())
                    except ValueError:
                        errors.append(f"OpenAPI $ref escapes package at {pointer}: {v}")
                        continue
                    if not resolved.exists():
                        errors.append(f"OpenAPI unresolved local $ref at {pointer}: {v}")
                        continue
                    if fragment:
                        try:
                            if resolved.suffix.lower() in {".yaml", ".yml"}:
                                target_doc = load_yaml(resolved)
                            else:
                                target_doc = json.loads(resolved.read_text(encoding="utf-8"))
                            resolve_pointer(target_doc, fragment)
                        except Exception as exc:
                            errors.append(f"OpenAPI unresolved local JSON Pointer at {pointer}: {v} ({exc})")
                walk(v, f"{pointer}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{pointer}[{i}]")
    walk(openapi)
    return errors


def check_manifest(write_manifest: bool) -> list[str]:
    manifest = ROOT / "MANIFEST.sha256"
    entries = []
    for path in all_files():
        if path == manifest:
            continue
        rel = path.relative_to(ROOT).as_posix()
        entries.append(f"{sha256(path)}  {rel}")
    entries.sort(key=lambda line: line.split("  ", 1)[1])
    expected = "\n".join(entries) + "\n"
    if write_manifest:
        manifest.write_text(expected, encoding="utf-8", newline="\n")
        print(f"WROTE manifest: {len(entries)} files")
        return []
    if not manifest.exists():
        return ["MANIFEST.sha256 is missing; run with --write-manifest"]
    actual = manifest.read_text(encoding="utf-8")
    if actual != expected:
        # Compare as path->hash dictionaries so platform path ordering cannot cause a false failure.
        def parse(text: str) -> dict[str, str]:
            parsed: dict[str, str] = {}
            for line in text.splitlines():
                if not line.strip():
                    continue
                digest, rel = line.split("  ", 1)
                parsed[rel] = digest
            return parsed

        expected_map = parse(expected)
        actual_map = parse(actual)
        missing = sorted(set(expected_map) - set(actual_map))
        extra = sorted(set(actual_map) - set(expected_map))
        changed = sorted(k for k in expected_map.keys() & actual_map.keys() if expected_map[k] != actual_map[k])
        if missing or extra or changed:
            details = []
            if missing:
                details.append(f"missing={missing[:5]}")
            if extra:
                details.append(f"extra={extra[:5]}")
            if changed:
                details.append(f"changed={changed[:5]}")
            return [f"MANIFEST.sha256 does not match current package contents ({'; '.join(details)}); run with --write-manifest"]
        # Same path/hash set, different text order: rewrite canonical order.
        print("PASS manifest: content matches; normalizing line order")
        if write_manifest is False:
            manifest.write_text(expected, encoding="utf-8", newline="\n")
        return []
    print(f"PASS manifest: {len(entries)} files")
    return []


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


def check_gate_evidence() -> list[str]:
    """Validate the gate evidence manifest against schemas, bytes and claims.

    A PASS is only accepted when an independent supervisor re-run is recorded,
    every command exited 0, and every referenced artifact exists with the stated
    SHA-256. Executor-only evidence stays PARTIAL/UNVERIFIED.
    """
    errors: list[str] = []
    manifest_path = ROOT / "_GATE_EVIDENCE" / "GATE_EVIDENCE.json"
    schema_path = SCHEMA_DIR / "gate-evidence.schema.json"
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

    gate_map_path = ROOT / "docs" / "05_plan" / "GATE_MAP.md"
    gate_map_text = gate_map_path.read_text(encoding="utf-8") if gate_map_path.is_file() else ""

    def check_artifact(label: str, artifact: str, digest: str) -> None:
        artifact_path = (ROOT / artifact).resolve()
        try:
            artifact_path.relative_to(ROOT.resolve())
        except ValueError:
            errors.append(f"{label}: artifact escapes the package: {artifact}")
            return
        if not artifact_path.is_file():
            errors.append(f"{label}: artifact does not exist: {artifact}")
            return
        if sha256(artifact_path) != digest:
            errors.append(f"{label}: artifact sha256 does not match: {artifact}")

    for gate in gates:
        label = gate.get("gate", "<unknown>")
        evidence_md = gate.get("evidence_md", "")
        expected_evidence = GATE_EVIDENCE_FILES.get(label)
        if expected_evidence is None or evidence_md != expected_evidence:
            errors.append(
                f"{label}: evidence file must be the gate's canonical path "
                f"{expected_evidence!r}, found {evidence_md!r}"
            )
        evidence_path = ROOT / evidence_md
        if not evidence_path.is_file():
            errors.append(f"{label}: evidence file does not exist: {evidence_md}")
            evidence_text = ""
        else:
            evidence_text = evidence_path.read_text(encoding="utf-8")
            if evidence_md not in gate_map_text:
                errors.append(f"{label}: evidence file is not referenced by GATE_MAP.md")
        short_commit = str(gate.get("commit", ""))[:7]
        if short_commit and short_commit not in evidence_text:
            errors.append(f"{label}: commit {short_commit} is not referenced in {evidence_md}")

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
                    errors.append(
                        f"{label}: PASS conflicts with evidence text marker {marker!r}"
                    )
                    break

    for record in manifest.get("delivery_ci", []):
        pull_request = record.get("pull_request")
        if record.get("jobs_passed", 0) > record.get("jobs_total", 0):
            errors.append(f"PR #{pull_request}: jobs_passed exceeds jobs_total")
        artifact = record.get("artifact", "")
        artifact_path = (ROOT / artifact).resolve()
        try:
            artifact_path.relative_to(ROOT.resolve())
        except ValueError:
            errors.append(f"PR #{pull_request}: CI artifact escapes the package: {artifact}")
            continue
        if not artifact_path.is_file():
            errors.append(f"PR #{pull_request}: CI artifact does not exist: {artifact}")
            continue
        if sha256(artifact_path) != record.get("sha256"):
            errors.append(f"PR #{pull_request}: CI artifact sha256 does not match")
        if artifact_path.suffix.lower() in {".txt", ".md", ".json", ".jsonl", ".csv", ".log"}:
            if str(record.get("merge_commit", ""))[:7] not in artifact_path.read_text(
                encoding="utf-8"
            ):
                errors.append(
                    f"PR #{pull_request}: merge commit is not recorded in the CI artifact"
                )

    if not errors:
        print(f"PASS gate evidence: {len(gates)} gates, schema and artifact hashes checked")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-manifest", action="store_true", help="regenerate MANIFEST.sha256")
    parser.add_argument("--check-manifest", action="store_true", help="verify MANIFEST.sha256")
    args = parser.parse_args()

    errors: list[str] = []
    files = all_files()

    # Parse every JSON file.
    json_files = [p for p in files if p.suffix.lower() == ".json"]
    for path in json_files:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"JSON parse error {path.relative_to(ROOT)}: {exc}")
    print(f"JSON parsed: {len(json_files)} files")

    # Parse every YAML file and reject duplicate keys.
    yaml_files = [p for p in files if p.suffix.lower() in {".yaml", ".yml"}]
    yaml_docs: dict[Path, object] = {}
    for path in yaml_files:
        try:
            yaml_docs[path] = load_yaml(path)
        except Exception as exc:
            errors.append(f"YAML parse/duplicate-key error {path.relative_to(ROOT)}: {exc}")
    print(f"YAML parsed: {len(yaml_docs)}/{len(yaml_files)} files")

    # JSON Schema meta-validation and local registry.
    schema_files = sorted(SCHEMA_DIR.glob("*.schema.json"))
    schemas: dict[str, dict] = {}
    for path in schema_files:
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(obj)
            schemas[path.name] = obj
        except Exception as exc:
            errors.append(f"JSON Schema invalid {path.relative_to(ROOT)}: {exc}")
    print(f"JSON Schemas meta-valid: {len(schemas)}/{len(schema_files)}")
    registry = build_registry(schemas)

    # Validate documented canonical examples.
    examples = [
        ("effect-contract.schema.json", ROOT / "docs/04_api/examples/refund.contract.yaml", "yaml"),
        ("scenario.schema.json", ROOT / "docs/04_api/examples/late-commit.scenario.yaml", "yaml"),
        ("scenario-catalog.schema.json", ROOT / "docs/06_testing/scenario_catalog.yaml", "yaml"),
        ("report.schema.json", ROOT / "docs/04_api/examples/run-report.json", "json"),
    ]
    schema_map = {name: obj for name, obj in schemas.items()}
    for schema_name, example_path, fmt in examples:
        try:
            value = load_yaml(example_path) if fmt == "yaml" else json.loads(example_path.read_text(encoding="utf-8"))
            validate_json_schema_example(schema_map[schema_name], value, registry, str(example_path.relative_to(ROOT)))
        except Exception as exc:
            errors.append(f"Example validation failed {example_path.relative_to(ROOT)}: {exc}")

    # Cross-file semantic sanity for the reference refund effect identity.
    refund_contract = load_yaml(ROOT / "docs/04_api/examples/refund.contract.yaml")
    if "provider_payment_id" not in refund_contract.get("effect_fields", []):
        errors.append("Refund Effect Contract must fingerprint provider_payment_id")
    if not any(inv.get("type") == "field_equals" and inv.get("field") == "provider_payment_id" for inv in refund_contract.get("invariants", [])):
        errors.append("Refund Effect Contract must assert the provider payment authorization identity")

    # JSONL event example: schema + unique IDs + monotonic sequence + report count consistency.
    event_file = ROOT / "docs/04_api/examples/run-events.jsonl"
    parsed_events = []
    if event_file.exists() and "event.schema.json" in schema_map:
        for line_no, line in enumerate(event_file.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                validate_json_schema_example(schema_map["event.schema.json"], event, registry, f"run-events.jsonl:{line_no}")
                parsed_events.append(event)
            except Exception as exc:
                errors.append(f"Event example invalid at line {line_no}: {exc}")
        event_ids = [e.get("event_id") for e in parsed_events]
        seqs = [e.get("sequence_no") for e in parsed_events]
        if len(event_ids) != len(set(event_ids)):
            errors.append("run-events.jsonl contains duplicate event_id values")
        if seqs != list(range(1, len(seqs) + 1)):
            errors.append("run-events.jsonl sequence_no must be contiguous and start at 1")
        if len({e.get("run_id") for e in parsed_events}) > 1:
            errors.append("run-events.jsonl example must contain a single run_id")
        report_path = ROOT / "docs/04_api/examples/run-report.json"
        if report_path.exists():
            report = json.loads(report_path.read_text(encoding="utf-8"))
            linked = report.get("correlation_summary", {}).get("linked_events")
            if linked != len(parsed_events):
                errors.append(f"Run report linked_events={linked} but JSONL contains {len(parsed_events)} events")
            if report.get("run_id") and parsed_events and any(e.get("run_id") != report.get("run_id") for e in parsed_events):
                errors.append("Run report run_id does not match JSONL event run_id")
            if report_path.exists():
                verdict = report.get("oracle_verdict", {})
                snapshots = [e for e in parsed_events if e.get("event_type") == "oracle.snapshot.completed"]
                by_role = {e.get("attributes", {}).get("snapshot_role"): e.get("attributes", {}) for e in snapshots}
                if not {"baseline", "final"}.issubset(by_role):
                    errors.append("Run events must include explicit baseline and final Oracle snapshot events")
                else:
                    baseline = by_role["baseline"]
                    final = by_role["final"]
                    pairs = [("effect_count", "baseline_effect_count", "final_effect_count", "delta_effect_count"),
                             ("total_amount_minor", "baseline_amount_minor", "final_amount_minor", "delta_amount_minor")]
                    for event_field, baseline_field, final_field, delta_field in pairs:
                        if verdict.get(baseline_field) != baseline.get(event_field) or verdict.get(final_field) != final.get(event_field):
                            errors.append(f"Run report {baseline_field}/{final_field} does not match Oracle snapshot events")
                        if verdict.get(baseline_field) is not None and verdict.get(final_field) is not None and verdict.get(delta_field) != verdict[final_field] - verdict[baseline_field]:
                            errors.append(f"Run report {delta_field} is not equal to final minus baseline")
                    if verdict.get("baseline_snapshot_id") != baseline.get("snapshot_id"):
                        errors.append("Run report baseline_snapshot_id does not match baseline Oracle event")
                    if verdict.get("final_snapshot_id") != final.get("snapshot_id"):
                        errors.append("Run report final_snapshot_id does not match final Oracle event")
        print(f"PASS event stream consistency: {len(parsed_events)} events, unique IDs, contiguous sequence")

    # OpenAPI syntax and local references.
    openapi_path = ROOT / "docs/04_api/openapi.yaml"
    if openapi_path in yaml_docs:
        op = yaml_docs[openapi_path]
        if not isinstance(op, dict) or op.get("openapi") != "3.1.0":
            errors.append("OpenAPI document must declare openapi: 3.1.0")
        else:
            errors.extend(check_openapi_refs(op, openapi_path))
            paths = op.get("paths", {})
            # Scenario creation is an envelope, not the persisted immutable Scenario:
            # IDs/version/target_ref/contract_ref are server-resolved fields.
            scenario_schema = schema_map.get("scenario.schema.json", {})
            scenario_create = paths.get("/scenarios", {}).get("post", {}).get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {})
            persisted_props = scenario_schema.get("properties", {})
            create_props = scenario_create.get("properties", {})
            create_required = set(scenario_create.get("required", []))
            expected_required = {"project_id", "name", "target_id", "contract_id", "protocol_profile", "seed", "initial_state", "fault_plan", "observation", "agent_profile"}
            if not expected_required.issubset(create_required):
                errors.append(f"POST /scenarios missing required create fields: {sorted(expected_required - create_required)}")
            for field in ["initial_state", "observation", "agent_profile", "provider_profile", "server_profile", "experiment_arm", "expected_contract", "notes"]:
                if field in persisted_props and field not in create_props:
                    errors.append(f"POST /scenarios omits persisted Scenario field {field}")
            profile_enum = persisted_props.get("protocol_profile", {}).get("enum", [])
            if create_props.get("protocol_profile", {}).get("enum", []) != profile_enum:
                errors.append("POST /scenarios protocol_profile enum differs from persisted Scenario schema")
            if scenario_create.get("additionalProperties") is not False:
                errors.append("POST /scenarios create envelope must reject unknown fields")
            scenario_adapter_enum = persisted_props.get("agent_profile", {}).get("properties", {}).get("adapter", {}).get("enum", [])
            if scenario_adapter_enum != ["scripted", "llm"]:
                errors.append("MVP Scenario adapters must be limited to scripted and llm; Locus is a later adapter")

            run_create = paths.get("/runs", {}).get("post", {}).get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {})
            run_props = run_create.get("properties", {})
            if set(run_create.get("required", [])) != {"scenario_id"}:
                errors.append("POST /runs must require only scenario_id; optional overrides are resolved server-side")
            if "agent_profile" in run_props or "agent_profile_override" not in run_props:
                errors.append("POST /runs must use agent_profile_override, not an ambiguous agent_profile field")
            run_adapter_enum = run_props.get("agent_profile_override", {}).get("properties", {}).get("adapter", {}).get("enum", [])
            if run_adapter_enum != ["scripted", "llm"]:
                errors.append("MVP Run adapter override must be limited to scripted and llm")
            cost_budget = run_props.get("cost_budget_usd", {})
            budget_desc = cost_budget.get("description", "").lower()
            if cost_budget.get("default") == 0 or not ("positive finite cap" in budget_desc and "must never mean unlimited" in budget_desc):
                errors.append("POST /runs cost budget must never imply zero means unlimited or omit a safe finite LLM cap")
            if "/runs/{run_id}/cancel" not in paths:
                errors.append("OpenAPI missing run cancellation endpoint")
            if {"LocalControlBearer": []} not in op.get("security", []):
                errors.append("OpenAPI root must require LocalControlBearer")
            scheme = op.get("components", {}).get("securitySchemes", {}).get("LocalControlBearer", {})
            if scheme.get("type") != "http" or scheme.get("scheme") != "bearer":
                errors.append("OpenAPI LocalControlBearer must be HTTP Bearer")
            health_get = paths.get("/health", {}).get("get", {})
            if health_get.get("security") != []:
                errors.append("Only GET /health may opt out of OpenAPI Bearer security")
            for path_name, path_item in paths.items():
                for method, operation in path_item.items():
                    if method.lower() in {"get", "post", "put", "patch", "delete"} and isinstance(operation, dict):
                        if path_name != "/health" and operation.get("security") == []:
                            errors.append(f"OpenAPI operation unexpectedly disables Bearer auth: {method.upper()} {path_name}")
            print(f"OpenAPI parsed: {len(paths)} paths; Bearer security checked")

    # Markdown links.
    md_files = [p for p in files if p.suffix.lower() == ".md"]
    errors.extend(check_markdown_links(md_files))
    if not any("missing local link" in e or "link escapes" in e for e in errors):
        print(f"Markdown local links checked: {len(md_files)} files")

    # SVG and PNG integrity.
    svg_files = [p for p in files if p.suffix.lower() == ".svg"]
    for path in svg_files:
        try:
            etree.parse(str(path))
        except Exception as exc:
            errors.append(f"SVG invalid {path.relative_to(ROOT)}: {exc}")
    png_files = [p for p in files if p.suffix.lower() == ".png"]
    for path in png_files:
        try:
            with Image.open(path) as im:
                im.verify()
        except Exception as exc:
            errors.append(f"PNG invalid {path.relative_to(ROOT)}: {exc}")
    print(f"Diagrams checked: {len(svg_files)} SVG, {len(png_files)} PNG")

    # Cross-file semantic sanity checks.
    db = (ROOT / "database/schema.sql").read_text(encoding="utf-8")
    roles = (ROOT / "database/roles.sql").read_text(encoding="utf-8")
    if "idempotency_key TEXT NOT NULL" in db:
        errors.append("Raw idempotency key column found in database schema; persist an HMAC digest only")
    if "UNIQUE (provider_scope, idempotency_key_digest)" not in db:
        errors.append("Provider key digest must have a unique constraint")
    if "provider.refund_jobs" not in db or "provider.refund_effects" not in db:
        errors.append("Provider durable job and authoritative effect tables must both exist")
    if db.count("CREATE UNIQUE INDEX IF NOT EXISTS ux_provider_refund_effect_idempotency_key") != 1:
        errors.append("Provider effect idempotency index must be declared exactly once")
    if "WHERE provider_idempotency_key IS NOT NULL" in db:
        errors.append("Provider effect partial index references an obsolete/nonexistent column")
    if "WHERE provider_idempotency_key_digest IS NOT NULL" not in db:
        errors.append("Provider effect partial index must use provider_idempotency_key_digest")
    if "fk_provider_refund_job_completed_effect" not in db:
        errors.append("Provider refund job completion effect must reference an authoritative effect")
    if "allow_public_network" in db:
        errors.append("Target schema must not expose a persisted public-network bypass flag")
    if "environment_profile" not in db:
        errors.append("Target schema must persist the approved environment profile")
    setup_doc = (ROOT / "docs/08_operations/development_setup.md").read_text(encoding="utf-8")
    compose_doc = (ROOT / "infra/compose.dev.yml").read_text(encoding="utf-8")
    if "MIGRATION_DATABASE_URL" not in setup_doc or "MIGRATION_DATABASE_URL" not in (ROOT / ".env.example").read_text(encoding="utf-8"):
        errors.append("Development setup and .env example must separate the Alembic migration-owner credential")
    if "/docker-entrypoint-initdb.d/" in compose_doc:
        errors.append("Compose must not apply schema.sql/roles.sql automatically alongside Alembic migrations")
    if "alembic upgrade head" not in setup_doc or setup_doc.find("alembic upgrade head") > setup_doc.find("database/roles.sql"):
        errors.append("Bootstrap order must migrate tables before applying role grants")
    if not (ROOT / "database/migrations/README.md").exists():
        errors.append("Alembic migration policy handoff is missing")
    auth_doc = (ROOT / "docs/08_operations/local_authentication.md").read_text(encoding="utf-8")
    env_doc = (ROOT / ".env.example").read_text(encoding="utf-8")
    api_server_url = op.get("servers", [{}])[0].get("url", "") if isinstance(op, dict) else ""
    control_api_base = re.search(r"^CONTROL_API_BASE_URL=(.+)$", env_doc, re.M)
    if not control_api_base or not api_server_url.startswith(control_api_base.group(1).rstrip("/") + "/"):
        errors.append("CONTROL_API_BASE_URL origin must match the OpenAPI server origin and leave /api/v1 to the fixed BFF path map")
    model_cap = re.search(r"^MODEL_COST_LIMIT_USD=(.+)$", env_doc, re.M)
    try:
        if not model_cap or float(model_cap.group(1)) <= 0:
            errors.append(".env.example must provide a finite positive MODEL_COST_LIMIT_USD example for paid LLM runs")
    except (TypeError, ValueError):
        errors.append(".env.example MODEL_COST_LIMIT_USD must be numeric")
    required_config_keys = [
        "ASL_CONTROL_API_TOKEN",
        "ASL_UI_BOOTSTRAP_TOKEN",
        "ASL_SESSION_SECRET",
        "ASL_ALLOWED_ORIGINS",
        "CONTROL_API_BASE_URL",
    ]
    if any(key not in env_doc for key in required_config_keys):
        errors.append(".env.example is missing one or more required local auth/config keys")
    for route in ["/api/auth/login", "/api/auth/csrf", "/api/auth/logout", "/api/control/{fixed-path}"]:
        if route not in auth_doc:
            errors.append(f"Local BFF route contract is missing {route}")
    if "copied cookie cannot be server-revoked" not in auth_doc:
        errors.append("Stateless local session revocation limitation must be documented")
    if "ACTIONSEMANTICS_TEST_MODE" in (ROOT / "docs/03_architecture/system_architecture.md").read_text(encoding="utf-8"):
        errors.append("Unknown fault-hook environment variable; use ASL_TEST_MODE")
    if "ASL_TEST_MODE" not in (ROOT / "docs/03_architecture/system_architecture.md").read_text(encoding="utf-8"):
        errors.append("Architecture must use the canonical ASL_TEST_MODE variable")
    if not any("asl_payment_writer" in line and "provider.refund_jobs" in line for line in roles.splitlines()):
        errors.append("Payment role must own provider refund jobs")
    if "ON provider.refund_effects TO asl_oracle_ro" not in roles or "ON provider.refund_jobs TO asl_oracle_ro" not in roles:
        errors.append("Oracle must have column-level read-only access to effect and job evidence")
    oracle_grants = "\n".join(line for line in roles.splitlines() if "asl_oracle_ro" in line)
    if "GRANT SELECT ON provider." in oracle_grants:
        errors.append("Oracle must not receive unrestricted SELECT on provider tables")
    if "provider.idempotency_records" not in " ".join(line for line in roles.splitlines() if "asl_payment_writer" in line):
        errors.append("Payment simulator role must access its idempotency ledger")
    if not re.search(r"GRANT\s+USAGE\s+ON\s+SCHEMA\s+provider\s*,\s*business\s+TO\s+asl_payment_writer", roles, re.I):
        errors.append("Payment simulator role must have USAGE on provider and the explicitly needed business projection schema")
    if not re.search(r"GRANT\s+SELECT\s*,\s*INSERT\s*,\s*UPDATE\s+ON\s+business\.refund_read_model\s+TO\s+asl_payment_writer", roles, re.I):
        errors.append("Payment simulator role must have explicit read-model projection write grant")
    if re.search(r"GRANT[^;]*ON ALL SEQUENCES IN SCHEMA (control|business|provider)", roles, re.I | re.S) or re.search(r"ALTER DEFAULT PRIVILEGES IN SCHEMA (control|business|provider) GRANT .*ON SEQUENCES", roles, re.I):
        errors.append("UUID-only reference schema must not grant blanket/default sequence access; future sequences require exact-object grants")
    if re.search(r"CREATE\s+(?:TEMP(?:ORARY)?\s+)?SEQUENCE|\bSERIAL\b|GENERATED\s+.*AS\s+IDENTITY", db, re.I):
        errors.append("Reference schema now uses sequences/identity columns; update the least-privilege role policy with exact sequence grants")
    if re.search(r"GRANT[^;]*ON\s+ALL\s+TABLES\s+IN\s+SCHEMA\s+business[^;]*TO\s+asl_payment_writer", roles, re.I | re.S):
        errors.append("Payment simulator role must not receive broad privileges on all business tables")
    # Parse GRANT statements and reject UPDATE/DELETE on append-only tables.
    immutable_tables = [
        "control.run_events", "control.oracle_snapshots", "control.effect_contracts",
        "control.scenarios", "control.artifacts", "provider.refund_effects"
    ]
    for grant_match in re.finditer(r"GRANT\s+(.+?)\s+ON\s+(.+?);", roles, re.I | re.S):
        privileges = {part.strip().upper() for part in grant_match.group(1).split(",")}
        objects = grant_match.group(2)
        for table in immutable_tables:
            if table.lower() in objects.lower() and privileges.intersection({"UPDATE", "DELETE", "ALL", "ALL PRIVILEGES"}):
                errors.append(f"Append-only table {table} has a forbidden UPDATE/DELETE/ALL grant")
    for login_role in ["asl_control_login", "asl_business_login", "asl_payment_login", "asl_oracle_login"]:
        if not re.search(rf"REVOKE\s+ALL\s+PRIVILEGES\s+ON\s+SCHEMA.*?FROM\s+.*?{login_role}", roles, re.I | re.S):
            errors.append(f"Direct schema grants are not scrubbed from {login_role}")
    if "get_refund_status" not in (ROOT / "docs/03_architecture/agent_adapter_spec.md").read_text(encoding="utf-8") or "get_refund_summary" not in (ROOT / "docs/03_architecture/agent_adapter_spec.md").read_text(encoding="utf-8"):
        errors.append("Reference tools must document authoritative status and eventual summary separately")
    oracle_doc = (ROOT / "docs/03_architecture/effect_oracle_design.md").read_text(encoding="utf-8")
    if "No row found is not" not in oracle_doc or "linearizable operation registry" not in oracle_doc:
        errors.append("Oracle must not infer NOT_DISPATCHED from an absent job row without a dispatch fence")
    for required_phrase in ["baseline_snapshot_id", "final_snapshot_id", "delta_effect_count", "monotonic", "UNKNOWN"]:
        if required_phrase not in oracle_doc:
            errors.append(f"Oracle baseline/final delta semantics missing: {required_phrase}")
    report_oracle_props = schema_map.get("report.schema.json", {}).get("properties", {}).get("oracle_verdict", {}).get("properties", {})
    for field in ["baseline_effect_count", "final_effect_count", "delta_effect_count", "baseline_amount_minor", "final_amount_minor", "delta_amount_minor", "baseline_snapshot_id", "final_snapshot_id"]:
        if field not in report_oracle_props:
            errors.append(f"Run report Oracle verdict missing explicit baseline/final/delta field {field}")
    if "effect_count" in report_oracle_props or "total_amount_minor" in report_oracle_props:
        errors.append("Run report must not expose ambiguous lifetime-only effect_count/total_amount_minor fields")
    oracle_grants = " ".join(line for line in roles.splitlines() if "asl_oracle_ro" in line)
    if "provider.idempotency_records" in oracle_grants:
        errors.append("Oracle must not read provider idempotency records")
    if "provider.idempotency_records" in roles and not any(
        line.startswith("GRANT SELECT ON provider.refund_effects") and "provider.idempotency_records" in line
        for line in roles.splitlines()
    ):
        print("PASS Oracle grant boundary: idempotency ledger excluded")

    # Cross-file schema/database/contract consistency.
    run_events_table = re.search(r"CREATE TABLE IF NOT EXISTS control\.run_events \(.*?\n\);", db, re.S)
    if not run_events_table or "attempt_origin TEXT NOT NULL" not in run_events_table.group(0):
        errors.append("control.run_events must persist attempt_origin to match the event envelope")
    for table_name, table_marker in [("provider.refund_jobs", "CANCELLED_BEFORE_COMMIT"), ("business.refund_cases", "CANCELLED_BEFORE_COMMIT")]:
        block = re.search(rf"CREATE TABLE IF NOT EXISTS {re.escape(table_name)} \(.*?\n\);", db, re.S)
        if not block or table_marker not in block.group(0):
            errors.append(f"{table_name} must persist the CANCELLED_BEFORE_COMMIT terminal state")
    oracle_table = re.search(r"CREATE TABLE IF NOT EXISTS control\.oracle_snapshots \(.*?\n\);", db, re.S)
    if not oracle_table or "CANCELLED_BEFORE_COMMIT" not in oracle_table.group(0):
        errors.append("control.oracle_snapshots outcome must include CANCELLED_BEFORE_COMMIT")
    if "CANCELLED_BEFORE_COMMIT" not in schema_map.get("report.schema.json", {}).get("properties", {}).get("oracle_verdict", {}).get("properties", {}).get("outcome", {}).get("enum", []):
        errors.append("Run report schema must include CANCELLED_BEFORE_COMMIT Oracle outcome")

    # Effect Contract field groups and canonicalization implementation contract.
    effect_fields = set(refund_contract.get("effect_fields", []))
    optional_fields = set(refund_contract.get("optional_effect_fields", []))
    ignored_fields = set(refund_contract.get("ignored_fields", []))
    if effect_fields & optional_fields:
        errors.append("Effect Contract effect_fields and optional_effect_fields must be disjoint")
    if (effect_fields | optional_fields) & ignored_fields:
        errors.append("Effect Contract effect fields must not overlap ignored_fields")
    if "reason" not in ignored_fields or "reason" in optional_fields:
        errors.append("Sample refund reason is descriptive and must be excluded from the sample fingerprint")
    canonical_doc = ROOT / "docs/03_architecture/canonicalization_spec.md"
    if not canonical_doc.exists() or "RFC 8785" not in canonical_doc.read_text(encoding="utf-8"):
        errors.append("Versioned canonicalization specification (RFC 8785 JCS) is missing")
    vectors_path = ROOT / "docs/04_api/examples/fingerprint-test-vectors.json"
    if not vectors_path.exists():
        errors.append("Fingerprint golden test vectors are missing")
    else:
        try:
            vectors_doc = json.loads(vectors_path.read_text(encoding="utf-8"))
            for vec in vectors_doc.get("vectors", []):
                exclude = set(vec.get("exclude_fields", []))
                a = vec.get("payload_a")
                if a is not None:
                    payload_a = {k: v for k, v in a.items() if k not in exclude}
                    canonical_a = json.dumps(payload_a, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
                    digest_a = hashlib.sha256(canonical_a).hexdigest()
                    if vec.get("expected_sha256") and digest_a != vec.get("expected_sha256"):
                        errors.append(f"Fingerprint vector digest mismatch: {vec.get('id')}")
                    if vec.get("expected_sha256_a") and digest_a != vec.get("expected_sha256_a"):
                        errors.append(f"Fingerprint vector A digest mismatch: {vec.get('id')}")
                b = vec.get("payload_b")
                if b is not None:
                    payload_b = {k: v for k, v in b.items() if k not in exclude}
                    canonical_b = json.dumps(payload_b, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
                    digest_b = hashlib.sha256(canonical_b).hexdigest()
                    if vec.get("expected_sha256_b") and digest_b != vec.get("expected_sha256_b"):
                        errors.append(f"Fingerprint vector B digest mismatch: {vec.get('id')}")
                    if vec.get("expected_same_fingerprint") is True and a is not None and digest_a != digest_b:
                        errors.append(f"Fingerprint vector expected same digest: {vec.get('id')}")
                    if vec.get("expected_same_fingerprint") is False and a is not None and digest_a == digest_b:
                        errors.append(f"Fingerprint vector expected different digest: {vec.get('id')}")
            print(f"PASS fingerprint fixture consistency: {len(vectors_doc.get('vectors', []))} vectors (not full RFC 8785 conformance)")
        except Exception as exc:
            errors.append(f"Fingerprint vectors invalid: {exc}")

    # Scenario financial seed sanity: both duplicate attempts fit captured amount;
    # duplication is per logical action, not a provider authorization ceiling breach.
    seed_path = ROOT / "docs/04_api/examples/refund-seed.yaml"
    try:
        seed_doc = load_yaml(seed_path)
        if seed_doc["payment_authorization"]["captured_amount_minor"] < 2 * seed_doc["refund_case"]["requested_amount_minor"]:
            errors.append("Refund seed must allow both delayed attempts to commit within captured amount")
    except Exception as exc:
        errors.append(f"Refund seed example invalid: {exc}")
    catalog = yaml_docs.get(ROOT / "docs/06_testing/scenario_catalog.yaml", {})
    for scenario in catalog.get("scenarios", []):
        initial = scenario.get("initial_state")
        if initial:
            required_seed_fields = {"refund_case_id", "order_id", "provider_payment_id", "amount_minor", "currency", "order_total_minor", "captured_amount_minor"}
            if not required_seed_fields.issubset(initial):
                errors.append(f"Scenario {scenario.get('id')} initial_state missing financial baseline fields")
            elif initial["captured_amount_minor"] < initial["amount_minor"] or initial["order_total_minor"] < initial["captured_amount_minor"]:
                errors.append(f"Scenario {scenario.get('id')} has inconsistent order/captured/refund amounts")

    # Machine-readable task IDs and dependencies must be internally consistent.
    backlog_path = ROOT / "docs/05_plan/task_backlog.yaml"
    backlog = yaml_docs.get(backlog_path, {})
    task_ids = []
    task_dependencies = []
    for epic in backlog.get("epics", []) if isinstance(backlog, dict) else []:
        for task in epic.get("tasks", []):
            task_ids.append(task.get("id"))
            task_dependencies.extend((task.get("id"), dep) for dep in task.get("depends_on", []))
    if len(task_ids) != len(set(task_ids)):
        errors.append("Task backlog contains duplicate task IDs")
    task_id_set = set(task_ids)
    for task_id, dependency in task_dependencies:
        if dependency not in task_id_set:
            errors.append(f"Task {task_id} depends on unknown task {dependency}")
    if "ASL-0005" not in task_id_set:
        errors.append("Task backlog must include the P0 local auth/BFF implementation task ASL-0005")
    for epic in backlog.get("epics", []) if isinstance(backlog, dict) else []:
        if not epic.get("acceptance_gates"):
            errors.append(f"Epic {epic.get('id')} is missing acceptance_gates mapping")

    # Gate map must cover every acceptance gate and every epic.
    gate_map_path = ROOT / "docs/05_plan/GATE_MAP.md"
    if not gate_map_path.exists():
        errors.append("docs/05_plan/GATE_MAP.md is missing")
    else:
        gate_map = gate_map_path.read_text(encoding="utf-8")
        for i in range(8):
            if f"Gate {i}" not in gate_map:
                errors.append(f"GATE_MAP.md does not mention Gate {i}")
        for i in range(10):
            if f"EPIC-{i:02d}" not in gate_map:
                errors.append(f"GATE_MAP.md does not mention EPIC-{i:02d}")

    # Event catalog and event schema must use the same canonical event vocabulary.
    catalog_path = ROOT / "docs/03_architecture/event_catalog.md"
    event_schema = schema_map.get("event.schema.json")
    if catalog_path.exists() and event_schema:
        catalog_text = catalog_path.read_text(encoding="utf-8")
        catalog_events = set(re.findall(r"^\| `([a-z][a-z0-9_.]+)` \|", catalog_text, re.M))
        enum_sets = event_schema.get("properties", {}).get("event_type", {}).get("anyOf", [])
        schema_events = set(enum_sets[0].get("enum", [])) if enum_sets else set()
        if catalog_events != schema_events:
            errors.append(
                "Event catalog/schema vocabulary mismatch: "
                f"catalog_only={sorted(catalog_events - schema_events)[:5]}, "
                f"schema_only={sorted(schema_events - catalog_events)[:5]}"
            )

    # Payment Simulator must be representable as a fault owner.
    fault_schema = schema_map.get("fault-plan.schema.json")
    if fault_schema:
        layers = fault_schema.get("$defs", {}).get("fault", {}).get("properties", {}).get("layer", {}).get("enum", [])
        if "payment_simulator" not in layers:
            errors.append("fault-plan.schema.json must include payment_simulator in the layer enum")

    # Package version stamps must agree across the handoff files.
    version_text = (ROOT / "PACKAGE_VERSION.txt").read_text(encoding="utf-8")
    version_match = re.search(r"Package version:\s*([0-9.]+)", version_text)
    if not version_match:
        errors.append("PACKAGE_VERSION.txt is missing a package version")
    else:
        version = version_match.group(1)
        for rel in ["README.md", "BUILD_VALIDATION.md", "docs/FINAL_QA_AND_CHANGELOG.md"]:
            if version not in (ROOT / rel).read_text(encoding="utf-8"):
                errors.append(f"{rel} does not mention current package version {version}")

    # The product must not claim a persisted Workspace entity or full MCP certification.
    prd_text = (ROOT / "docs/01_product/PRD.md").read_text(encoding="utf-8")
    if "创建 Workspace 和 Project" in prd_text:
        errors.append("PRD describes Workspace CRUD but the data/API model has no Workspace entity")
    prd_lower = prd_text.lower()
    if not ("not a complete mcp conformance suite" in prd_lower or "not a full mcp conformance suite" in prd_lower or "不替代完整 conformance suite" in prd_lower):
        errors.append("PRD must explicitly state that this is not a full MCP conformance suite")

    # Risk IDs must be unique; duplicated IDs make the risk register non-actionable.
    risk_text = (ROOT / "docs/05_plan/risk_register.md").read_text(encoding="utf-8")
    risk_ids = re.findall(r"^\| (R-\d+) \|", risk_text, re.M)
    if len(risk_ids) != len(set(risk_ids)):
        errors.append("Risk register contains duplicate IDs")

    # Protocol cancellation tests must prove the actual response is request-scoped SSE.
    protocol_doc = (ROOT / "docs/03_architecture/protocol_matrix.md").read_text(encoding="utf-8")
    for required_phrase in ["progress_callback=", "ctx.report_progress()", "Content-Type` is `text/event-stream"]:
        if required_phrase not in protocol_doc:
            errors.append(f"Protocol cancellation procedure missing requirement: {required_phrase}")
    for required_phrase in ["application/json", "text/event-stream", "MCP-Protocol-Version", "notification POST header rules are not defined", "`attempt_origin=CLIENT_SDK`"]:
        if required_phrase not in protocol_doc:
            errors.append(f"Protocol request/header behavior missing required detail: {required_phrase}")
    if "Mcp-Protocol-Version` | Every POST" in protocol_doc:
        errors.append("MCP-Protocol-Version scope is too broad; specify modern JSON-RPC request POSTs")

    # If Graphviz is installed, parse every canonical DOT source (not merely its SVG preview).
    dot = shutil.which("dot")
    if dot:
        for dot_file in sorted((ROOT / "diagrams/graphviz").glob("*.dot")):
            proc = subprocess.run([dot, "-Tsvg", str(dot_file), "-o", "/dev/null"], capture_output=True, text=True)
            if proc.returncode != 0:
                errors.append(f"Graphviz source invalid {dot_file.relative_to(ROOT)}: {proc.stderr.strip()}")
        print(f"Graphviz source checks: {len(list((ROOT / 'diagrams/graphviz').glob('*.dot')))} DOT files")
    else:
        print("Graphviz source checks: skipped (dot executable unavailable)")

    # Fault trigger names must appear in the event catalog (or be custom namespaced).
    event_doc = ROOT / "docs/03_architecture/event_catalog.md"
    if event_doc.exists() and ROOT / "docs/06_testing/scenario_catalog.yaml" in yaml_docs:
        text = event_doc.read_text(encoding="utf-8")
        catalog = yaml_docs[ROOT / "docs/06_testing/scenario_catalog.yaml"]
        canonical = set(re.findall(r"`([a-z][a-z0-9_.-]+)`", text))
        for scenario in catalog.get("scenarios", []):
            for fault in scenario.get("fault_plan", []):
                trigger = fault.get("trigger", "")
                if trigger not in canonical and not trigger.startswith("custom."):
                    errors.append(f"Unregistered fault trigger {trigger!r} in scenario {scenario.get('id')}")

    # Text artifacts must stay LF, so sha256sum/git diffs are stable across Windows/Linux.
    text_suffixes = {".md", ".mdc", ".yaml", ".yml", ".json", ".jsonl", ".py", ".sql", ".txt", ".csv", ".dot", ".mmd", ".sha256"}
    crlf_files = [
        p.relative_to(ROOT).as_posix()
        for p in all_files()
        if p.suffix.lower() in text_suffixes and b"\r\n" in p.read_bytes()
    ]
    if crlf_files:
        errors.append(f"CRLF line endings found in text artifacts: {crlf_files[:5]}")
    else:
        print("Line endings: LF")

    # Gate evidence provenance: status, commands, artifacts and hashes.
    errors.extend(check_gate_evidence())

    # Manifest handling last, so it can include all prior QA files.
    if args.write_manifest:
        errors.extend(check_manifest(write_manifest=True))
    elif args.check_manifest:
        errors.extend(check_manifest(write_manifest=False))

    if errors:
        print("\nFAILURES:")
        for err in errors:
            print(f"- {err}")
        print(f"\n{len(errors)} validation error(s)")
        return 1
    print("\nALL STATIC SPECIFICATION CHECKS PASSED")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
