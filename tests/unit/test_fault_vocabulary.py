"""The fault-plan schema and the compiler share one fault-type vocabulary."""

from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "docs/04_api/fault-plan.schema.json"
COMPILER = ROOT / "services/faults/compiler.py"


def _schema_types() -> set[str]:
    document = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return set(document["$defs"]["fault"]["properties"]["type"]["enum"])


def _compiler_schema_types() -> set[str]:
    tree = ast.parse(COMPILER.read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", "") == "SCHEMA_FAULT_TYPES"
        ):
            value = node.value
            if isinstance(value, ast.Call):
                return set(ast.literal_eval(value.args[0]))
            return set(ast.literal_eval(value))
    raise AssertionError("SCHEMA_FAULT_TYPES not found in services/faults/compiler.py")


def test_fault_type_vocabulary_is_shared() -> None:
    schema = _schema_types()
    compiler = _compiler_schema_types()
    assert schema, "fault-plan schema has no type enum"
    assert schema == compiler, {
        "schema_only": sorted(schema - compiler),
        "compiler_only": sorted(compiler - schema),
    }
