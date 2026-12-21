"""Safe declarative JSON payoff adapter (allowlisted implementations & declarative ASTs only)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from decimal import Decimal
from typing import Any

from ..exceptions import PayoffRegistrationError
from ..registry import RegisteredPayoffRecord
from ..resolution import select_version
from ..expressions.base import ExpressionNode
from ..expressions.serialisation import serialise_expression
from ..protocols import PayoffResolutionContext
from ..types import PayoffDefinition
from .base import BasePayoffAdapter, definition_from_external_mapping

__all__ = (
    "serialise_payoff_definition_json",
    "deserialise_payoff_definition_json",
    "JsonPayoffAdapter",
)


def serialise_payoff_definition_json(definition: PayoffDefinition) -> str:
    """Serialise a declarative :class:`PayoffDefinition` into canonical JSON (no executable code)."""
    payload: dict[str, Any] = {
        "payoff_id": str(definition.payoff_id),
        "payoff_type": definition.payoff_type.value,
        "version": definition.version,
        "currency": definition.currency,
        "unit": definition.unit,
        "parameters": dict(definition.parameters),
        "outcome_type": definition.outcome_type.value,
    }
    if definition.metadata:
        from dataclasses import fields
        payload["metadata"] = {f.name: getattr(definition.metadata, f.name) for f in fields(definition.metadata)}
    if definition.effective_period:
        period = definition.effective_period
        payload["effective_period"] = {"start": period.start and period.start.isoformat(),
                                       "end": period.end and period.end.isoformat()}
    if definition.expression is not None:
        if not isinstance(definition.expression.root, ExpressionNode):
            raise ValueError("Text-only formulas cannot be exported as executable expressions")
        payload["expression"] = {
            "expression_id": definition.expression.expression_id,
            "ast": serialise_expression(definition.expression.root),
            "version": definition.expression.version,
        }
    def encode(value):
        if isinstance(value, Mapping):
            return dict(value)
        if isinstance(value, Decimal) and value.is_finite():
            return {"$decimal": str(value)}
        raise TypeError(f"Unsupported payoff parameter {type(value).__name__}")

    return json.dumps(payload, sort_keys=True, default=encode, allow_nan=False)


def _load(raw):
    def decode(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON keys in payoff configuration")
        if set(obj) == {"$decimal"}:
            value = Decimal(obj["$decimal"])
            if not value.is_finite():
                raise ValueError("Expected finite decimal")
            return value
        return obj

    return json.loads(raw, parse_float=Decimal, object_pairs_hook=decode)


def deserialise_payoff_definition_json(
    raw_json: str,
    *,
    allowlisted_implementations: Iterable[str] | None = None,
) -> PayoffDefinition:
    """Safely deserialise a :class:`PayoffDefinition` from JSON, rejecting executable code or untrusted IDs."""
    parsed = _load(raw_json)
    allowlist = None if allowlisted_implementations is None else frozenset(allowlisted_implementations)
    return definition_from_external_mapping(parsed, allowlisted_implementations=allowlist)


class JsonPayoffAdapter(BasePayoffAdapter):
    """Loads declarative payoff definitions from JSON strings or files with strict security allowlisting."""

    def __init__(
        self,
        definitions: Mapping[str, PayoffDefinition] | Iterable[PayoffDefinition],
        *,
        provider_id: str = "json",
        capabilities: Iterable[str] = ("json", "declarative"),
    ) -> None:
        super().__init__(provider_id=provider_id, capabilities=capabilities)
        self._definitions: dict[str, dict[str, RegisteredPayoffRecord]] = {}
        for definition in definitions.values() if isinstance(definitions, Mapping) else definitions:
            record = RegisteredPayoffRecord(definition=definition, provider_id=provider_id, capabilities=self.capabilities)
            versions = self._definitions.setdefault(record.payoff_id, {})
            if record.version in versions:
                raise PayoffRegistrationError(f"Duplicate {record.payoff_id}@{record.version}")
            versions[record.version] = record

    @classmethod
    def from_json_str(
        cls,
        raw_json: str,
        *,
        provider_id: str = "json",
        allowlisted_implementations: Iterable[str] | None = None,
    ) -> JsonPayoffAdapter:
        parsed = _load(raw_json)
        allowlist = None if allowlisted_implementations is None else frozenset(allowlisted_implementations)
        defs: list[PayoffDefinition] = []
        if isinstance(parsed, list):
            for entry in parsed:
                d = definition_from_external_mapping(entry, allowlisted_implementations=allowlist)
                defs.append(d)
        elif isinstance(parsed, Mapping):
            if "payoff_id" in parsed:
                d = definition_from_external_mapping(parsed, allowlisted_implementations=allowlist)
                defs.append(d)
            else:
                for k, v in parsed.items():
                    if not isinstance(v, Mapping):
                        raise TypeError(f"JSON entry {k!r} must be an object")
                    entry = dict(v)
                    entry.setdefault("payoff_id", str(k))
                    d = definition_from_external_mapping(entry, allowlisted_implementations=allowlist)
                    defs.append(d)
        else:
            raise TypeError("JSON root must be an object or array of payoff definitions")
        return cls(defs, provider_id=provider_id)

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        provider_id: str = "json_file",
        allowlisted_implementations: Iterable[str] | None = None,
    ) -> JsonPayoffAdapter:
        raw = Path(path).read_text(encoding="utf-8")
        return cls.from_json_str(
            raw,
            provider_id=provider_id,
            allowlisted_implementations=allowlisted_implementations,
        )

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        ctx = context or PayoffResolutionContext(payoff_id=payoff_id)
        records = self._definitions.get(payoff_id, {}).values()
        return select_version(records, ctx).definition

    def list_payoff_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._definitions.keys()))
