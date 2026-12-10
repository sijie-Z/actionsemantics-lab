"""Every literal event type emitted by a service is in the event vocabulary."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "docs/03_architecture/event_catalog.md"
SCHEMA = ROOT / "docs/04_api/event.schema.json"
SERVICES = ROOT / "services"

CATALOG_ROW = re.compile(r"^\| `([a-z][a-z0-9_.-]+)` \|", re.MULTILINE)
LITERAL_EVENT = re.compile(r'(?:emit\(\s*|event_type=)"([a-z][a-z0-9_.-]+)"')


def _catalog_types() -> set[str]:
    return set(CATALOG_ROW.findall(CATALOG.read_text(encoding="utf-8")))


def _schema_types() -> set[str]:
    document = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return set(document["properties"]["event_type"]["anyOf"][0]["enum"])


def _emitted_literals() -> dict[str, set[str]]:
    """Literal event types passed to emit() or append_event(event_type=...)."""
    emitted: dict[str, set[str]] = {}
    for path in sorted(SERVICES.rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in LITERAL_EVENT.finditer(text):
            emitted.setdefault(match.group(1), set()).add(path.relative_to(ROOT).as_posix())
    return emitted


def test_catalog_and_schema_agree() -> None:
    assert _catalog_types() == _schema_types()


def test_every_emitted_event_type_is_in_the_vocabulary() -> None:
    emitted = _emitted_literals()
    # Guard against the regex silently matching nothing.
    assert "proxy.request.received" in emitted
    assert "custom.run.error" in emitted
    assert emitted
    catalog = _catalog_types()
    schema = _schema_types()
    unknown = {
        event: files
        for event, files in emitted.items()
        if event not in catalog or event not in schema
    }
    assert unknown == {}


ATTRIBUTE_FIELDS = ("source_component", "link_method", "confidence", "attempt_origin")


def _attribute_enums() -> dict[str, set[str]]:
    document = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return {field: set(document["properties"][field]["enum"]) for field in ATTRIBUTE_FIELDS}


def _attribute_literals(field: str) -> dict[str, set[str]]:
    pattern = re.compile(rf'{field}="([A-Za-z_]+)"')
    used: dict[str, set[str]] = {}
    for path in sorted(SERVICES.rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in pattern.finditer(text):
            used.setdefault(match.group(1), set()).add(path.relative_to(ROOT).as_posix())
    return used


@pytest.mark.parametrize("field", ATTRIBUTE_FIELDS)
def test_event_attribute_literals_are_in_the_schema(field: str) -> None:
    allowed = _attribute_enums()[field]
    used = _attribute_literals(field)
    assert used, f"no literal {field} values found to check"
    unknown = {value: files for value, files in used.items() if value not in allowed}
    assert unknown == {}, {field: sorted(unknown)}
