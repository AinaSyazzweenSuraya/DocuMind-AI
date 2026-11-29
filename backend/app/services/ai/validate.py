"""Validation stage: Validator and DuplicateLookup Protocols (design §3.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class DuplicateKey:
    values: tuple[str, ...]


@dataclass(frozen=True)
class ValidationRuleResult:
    rule_name: str
    passed: bool
    message: str | None = None


@runtime_checkable
class DuplicateLookup(Protocol):
    def has_earlier_duplicate(self, document_id: str, document_type: str, key: DuplicateKey) -> bool: ...


@runtime_checkable
class Validator(Protocol):
    def validate(self, document_id: str, document_type: str, data: dict[str, Any]) -> list[ValidationRuleResult]: ...
