"""In-memory immutable contract registry for Gate 3."""

from __future__ import annotations

import hashlib

from packages.contracts.canonical import canonical_bytes
from packages.contracts.models import EffectContract


class ContractRegistry:
    """Reject re-registering a contract_id/version with different content."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, int], str] = {}

    def register(self, contract: EffectContract) -> str:
        content = canonical_bytes(contract.model_dump(mode="json"))
        digest = hashlib.sha256(content).hexdigest()
        key = (contract.contract_id, contract.version)
        existing = self._entries.get(key)
        if existing is not None and existing != digest:
            raise ValueError("contract version is immutable")
        self._entries[key] = digest
        return digest

    def get(self, contract_id: str, version: int) -> str | None:
        return self._entries.get((contract_id, version))
