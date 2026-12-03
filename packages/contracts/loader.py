"""Contract loading and schema validation (Gate 3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from packages.contracts.models import EffectContract

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "docs/04_api/effect-contract.schema.json"


def load_raw(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    text = source.read_text(encoding="utf-8")
    if source.suffix.lower() in {".yaml", ".yml"}:
        value = yaml.safe_load(text)
    else:
        value = json.loads(text)
    if not isinstance(value, dict):
        raise TypeError("contract root must be an object")
    return value


def validate_contract(raw: dict[str, Any], *, schema_path: Path = SCHEMA_PATH) -> EffectContract:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(raw)
    return EffectContract.model_validate(raw)


def load_contract(path: str | Path) -> EffectContract:
    return validate_contract(load_raw(path))
