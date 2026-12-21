"""Shared adapter base class and security allowlist helpers for external payoff configurations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from ....core.conventions.types import EffectivePeriod

from ...specifications.identifiers import _text
from ..exceptions import UntrustedImplementationError
from ..expressions.serialisation import deserialise_expression
from ..protocols import PayoffResolutionContext
from ..types import PayoffDefinition, PayoffExpression, PayoffMetadata

__all__ = (
    "FORBIDDEN_EXECUTABLE_KEYS",
    "check_external_payload_security",
    "definition_from_external_mapping",
    "BasePayoffAdapter",
)

FORBIDDEN_EXECUTABLE_KEYS = frozenset(
    {
        "code",
        "python",
        "python_code",
        "exec",
        "eval",
        "lambda",
        "script",
        "source_code",
        "bytecode",
        "callable",
        "__import__",
    }
)


def check_external_payload_security(
    payload: Mapping[str, Any],
    *,
    allowlisted_implementations: frozenset[str] | None = None,
) -> None:
    """Enforce that external config payloads contain no executable code and only allowlisted implementations."""
    for key, val in payload.items():
        lk = str(key).strip().lower()
        if lk in FORBIDDEN_EXECUTABLE_KEYS:
            raise UntrustedImplementationError(
                f"External payoff configuration contains forbidden executable key {key!r}; "
                "use allowlisted implementation_id or declarative expressions only"
            )
        if isinstance(val, (list, tuple, set, frozenset)):
            for item in val:
                check_external_payload_security({"item": item}, allowlisted_implementations=allowlisted_implementations)
        if callable(val):
            raise UntrustedImplementationError(
                f"External payoff configuration key {key!r} contains an executable callable"
            )
        if isinstance(val, Mapping):
            check_external_payload_security(val, allowlisted_implementations=allowlisted_implementations)

    impl_id = payload.get("implementation_id")
    if impl_id is not None:
        if not isinstance(impl_id, str) or not impl_id.strip():
            raise UntrustedImplementationError("implementation_id must be a non-empty string")
        if impl_id not in (allowlisted_implementations or ()):
            raise UntrustedImplementationError(
                f"External payoff configuration references un-allowlisted implementation_id {impl_id!r}"
            )


def definition_from_external_mapping(
    payload: Mapping[str, Any],
    *,
    allowlisted_implementations: frozenset[str] | None = None,
) -> PayoffDefinition:
    """Safely construct a :class:`PayoffDefinition` from an untrusted external dict/JSON payload."""
    if not isinstance(payload, Mapping):
        raise TypeError(f"Expected Mapping payload, got {type(payload).__name__}")
    check_external_payload_security(payload, allowlisted_implementations=allowlisted_implementations)

    expr: PayoffExpression | None = None
    raw_expr = payload.get("expression")
    if raw_expr is not None:
        if isinstance(raw_expr, PayoffExpression):
            expr = raw_expr
        elif isinstance(raw_expr, Mapping):
            expr_id = str(raw_expr.get("expression_id") or f"{payload['payoff_id']}:expr")
            node_payload = raw_expr.get("ast") if "ast" in raw_expr else raw_expr
            if isinstance(node_payload, Mapping):
                node = deserialise_expression(node_payload)
                expr = PayoffExpression(expression_id=expr_id, root=node,
                                        version=raw_expr.get("version", "1.0"))
            else:
                raise UntrustedImplementationError("Declarative expression must be a valid expression AST mapping")
        else:
            raise UntrustedImplementationError("Declarative expression must be a mapping or PayoffExpression")

    params = dict(payload.get("parameters", {}))
    if payload.get("schema_version", "1.0.0") != "1.0.0":
        raise ValueError("Unsupported payoff schema version")
    for key in ("averaging", "settlement"):
        if key in payload and params.setdefault(key, payload[key]) != payload[key]:
            raise ValueError(f"Conflicting {key} declarations")
    settlement = params.get("settlement", {})
    if "currency" in payload and "currency" in settlement and payload["currency"] != settlement["currency"]:
        raise ValueError("Conflicting settlement currency")
    if "implementation_id" in payload and payload["implementation_id"] is not None:
        if params.setdefault("implementation_id", payload["implementation_id"]) != payload["implementation_id"]:
            raise UntrustedImplementationError("Conflicting implementation_id values")

    period = payload.get("effective_period")
    if isinstance(period, Mapping):
        def boundary(key):
            value = period.get(key)
            return date.fromisoformat(value) if isinstance(value, str) else value
        period = EffectivePeriod(start=boundary("start"), end=boundary("end"))

    return PayoffDefinition(
        effective_period=period,
        payoff_id=str(payload["payoff_id"]),
        payoff_type=payload.get("payoff_type", "custom"),
        version=str(payload.get("version", "1.0")),
        currency=payload.get("currency", settlement.get("currency")),
        outcome_type=settlement.get("outcome_type", payload.get("outcome_type", "cash")),
        metadata=PayoffMetadata(**payload["metadata"]) if payload.get("metadata") else None,
        unit=payload.get("unit"),
        expression=expr,
        parameters=params,
    )


class BasePayoffAdapter:
    """Common base for payoff adapters providing provider_id and capability metadata."""

    def __init__(
        self,
        *,
        provider_id: str,
        capabilities: Iterable[str] = (),
    ) -> None:
        self._provider_id = _text(provider_id, "provider_id")
        self._capabilities = frozenset(str(c) for c in capabilities)

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @property
    def capabilities(self) -> frozenset[str]:
        return self._capabilities

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition:
        raise NotImplementedError
