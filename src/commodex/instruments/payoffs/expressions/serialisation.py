"""Declarative JSON serialisation and allowlist-enforced deserialisation for payoff expressions (Section 6.4 & 6.5)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.enums import RoundingMode
from .aggregation import ArithmeticMean, Product, Sum, WeightedMean
from .arithmetic import (
    Absolute,
    Add,
    Divide,
    Maximum,
    Minimum,
    Multiply,
    Negate,
    NegativePart,
    PositivePart,
    Power,
    Round,
    Subtract,
)
from .base import (
    ExpressionLimits,
    ExpressionNode,
    ExpressionSecurityError,
    ExpressionSerialisationError,
)
from .comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from .conditional import IfElse
from .constants import Constant
from .currency import CurrencyConversion
from .functions import RegisteredFunction
from .logical import And, Not, Or
from .nodes import ALLOWED_NODE_CLASSES, ALLOWED_NODE_TYPES
from .path import ObservationCount, PathMaximum, PathMinimum
from .piecewise import Piecewise, PiecewiseCase
from .quantities import QuantityConversion
from .references import ExpressionReference
from .state import StateVariable
from .temporal import HistoricalObservation, TerminalObservation
from .types import SCHEMA_VERSION
from .variables import ContractParameter, ObservableValue, Variable

__all__ = (
    "serialise_expression",
    "serialise_expression_json",
    "deserialise_expression",
)

_SUPPORTED_SCHEMA_VERSIONS = frozenset({SCHEMA_VERSION})


def serialise_expression(
    expr: ExpressionNode,
    *,
    schema_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    """Serialise ``expr`` into the canonical declarative schema envelope (Section 6.4)."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")
    if type(expr) not in ALLOWED_NODE_CLASSES:
        raise ExpressionSecurityError(f"Disallowed expression node type: {type(expr).__name__}")
    if schema_version not in _SUPPORTED_SCHEMA_VERSIONS:
        raise ExpressionSerialisationError(f"Unsupported schema_version {schema_version!r}")
    return {
        "schema_version": schema_version,
        "expression": expr.to_dict(),
    }


def serialise_expression_json(
    expr: ExpressionNode,
    *,
    schema_version: str = SCHEMA_VERSION,
    indent: int | None = None,
) -> str:
    """Serialise ``expr`` to a deterministic JSON string."""
    payload = serialise_expression(expr, schema_version=schema_version)
    if indent is None:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return json.dumps(payload, sort_keys=True, indent=indent)


def deserialise_expression(
    payload: Mapping[str, Any] | str,
    *,
    limits: ExpressionLimits | None = None,
) -> ExpressionNode:
    """Deserialise a declarative JSON string or dictionary into an allowlisted :class:`ExpressionNode` AST."""
    lim = limits or ExpressionLimits()

    if isinstance(payload, str):
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ExpressionSerialisationError(f"Invalid JSON payload: {exc}") from exc
    elif isinstance(payload, Mapping):
        data = payload
    else:
        raise TypeError(f"Expected JSON string or Mapping (got {type(payload).__name__})")

    if not isinstance(data, Mapping):
        raise ExpressionSerialisationError("Top-level expression payload must be a JSON object")

    if "expression" in data:
        version = data.get("schema_version")
        if version not in _SUPPORTED_SCHEMA_VERSIONS:
            raise ExpressionSerialisationError(
                f"Unsupported or missing schema_version: {version!r} (expected {SCHEMA_VERSION!r})"
            )
        root_dict = data["expression"]
    else:
        root_dict = data

    node_counter = 0

    def _decode(obj: Any, depth: int) -> ExpressionNode:
        nonlocal node_counter
        node_counter += 1
        if depth > lim.max_depth:
            raise ExpressionSecurityError(f"Deserialised expression depth exceeds limit ({lim.max_depth})")
        if node_counter > lim.max_nodes:
            raise ExpressionSecurityError(f"Deserialised expression node count exceeds limit ({lim.max_nodes})")

        if not isinstance(obj, Mapping):
            raise ExpressionSerialisationError(f"Expression node must be a mapping (got {type(obj).__name__})")
        node_type = obj.get("type")
        if not isinstance(node_type, str) or node_type not in ALLOWED_NODE_TYPES:
            raise ExpressionSecurityError(f"Disallowed or unknown expression node type: {node_type!r}")

        def _req_operands(min_len: int = 1, exact_len: int | None = None) -> list[ExpressionNode]:
            raw_ops = obj.get("operands")
            if not isinstance(raw_ops, list):
                raise ExpressionSerialisationError(f"{node_type!r} requires an 'operands' list")
            if len(raw_ops) > lim.max_arity:
                raise ExpressionSecurityError(f"{node_type!r} operand count exceeds limit ({lim.max_arity})")
            if exact_len is not None and len(raw_ops) != exact_len:
                raise ExpressionSerialisationError(f"{node_type!r} requires exactly {exact_len} operands")
            if len(raw_ops) < min_len:
                raise ExpressionSerialisationError(f"{node_type!r} requires at least {min_len} operand(s)")
            return [_decode(item, depth + 1) for item in raw_ops]

        if node_type == "constant":
            if "value" not in obj:
                raise ExpressionSerialisationError("constant requires 'value'")
            val = obj["value"]
            if obj.get("value_type") == "boolean" or isinstance(val, bool):
                if not isinstance(val, bool):
                    raise ExpressionSerialisationError("boolean constant 'value' must be bool")
                return Constant(val)
            if isinstance(val, float):
                raise ExpressionSerialisationError("Numeric constants must be encoded as decimal strings or ints, not float")
            unit = obj.get("unit", "1")
            return Constant(Decimal(str(val)), unit=unit)

        if node_type == "variable":
            return Variable(obj["name"], expected_unit=obj.get("unit"))
        if node_type == "observable":
            return ObservableValue(obj["reference"], expected_unit=obj.get("unit"))
        if node_type == "contract_parameter":
            return ContractParameter(obj["name"], expected_unit=obj.get("unit"))
        if node_type == "state_variable":
            return StateVariable(obj["name"], expected_unit=obj.get("unit"))
        if node_type == "expression_reference":
            return ExpressionReference(obj["reference_id"])

        if node_type == "add":
            ops = _req_operands(min_len=2)
            acc = ops[0]
            for nxt in ops[1:]:
                acc = Add(acc, nxt)
            return acc
        if node_type == "subtract":
            ops = _req_operands(exact_len=2)
            return Subtract(ops[0], ops[1])
        if node_type == "multiply":
            ops = _req_operands(min_len=2)
            acc = ops[0]
            for nxt in ops[1:]:
                acc = Multiply(acc, nxt)
            return acc
        if node_type == "divide":
            ops = _req_operands(exact_len=2)
            return Divide(ops[0], ops[1])
        if node_type == "power":
            if "operands" in obj:
                ops = _req_operands(exact_len=2)
                return Power(ops[0], ops[1])
            return Power(_decode(obj["base"], depth + 1), _decode(obj["exponent"], depth + 1))

        if node_type == "negate":
            return Negate(_decode(obj["operand"], depth + 1))
        if node_type == "positive_part":
            return PositivePart(_decode(obj["operand"], depth + 1))
        if node_type == "negative_part":
            return NegativePart(_decode(obj["operand"], depth + 1))
        if node_type == "absolute":
            return Absolute(_decode(obj["operand"], depth + 1))
        if node_type == "round":
            return Round(
                _decode(obj["operand"], depth + 1),
                decimals=obj["decimals"],
                rounding_mode=RoundingMode(obj.get("rounding_mode", RoundingMode.HALF_EVEN.value)),
            )

        if node_type == "minimum":
            return Minimum(tuple(_req_operands(min_len=1)))
        if node_type == "maximum":
            return Maximum(tuple(_req_operands(min_len=1)))

        if node_type == "greater_than":
            ops = _req_operands(exact_len=2)
            return GreaterThan(ops[0], ops[1])
        if node_type == "greater_than_or_equal":
            ops = _req_operands(exact_len=2)
            return GreaterThanOrEqual(ops[0], ops[1])
        if node_type == "less_than":
            ops = _req_operands(exact_len=2)
            return LessThan(ops[0], ops[1])
        if node_type == "less_than_or_equal":
            ops = _req_operands(exact_len=2)
            return LessThanOrEqual(ops[0], ops[1])
        if node_type == "equal":
            ops = _req_operands(exact_len=2)
            return Equal(ops[0], ops[1])
        if node_type == "not_equal":
            ops = _req_operands(exact_len=2)
            return NotEqual(ops[0], ops[1])

        if node_type == "and":
            return And(tuple(_req_operands(min_len=1)))
        if node_type == "or":
            return Or(tuple(_req_operands(min_len=1)))
        if node_type == "not":
            return Not(_decode(obj["operand"], depth + 1))

        if node_type == "if_else":
            return IfElse(
                condition=_decode(obj["condition"], depth + 1),
                if_true=_decode(obj["if_true"], depth + 1),
                if_false=_decode(obj["if_false"], depth + 1),
            )

        if node_type == "piecewise":
            raw_cases = obj.get("cases")
            if not isinstance(raw_cases, list) or not raw_cases:
                raise ExpressionSerialisationError("piecewise requires a non-empty 'cases' list")
            if len(raw_cases) > lim.max_arity:
                raise ExpressionSecurityError(f"piecewise cases count exceeds limit ({lim.max_arity})")
            cases = tuple(
                PiecewiseCase(
                    condition=_decode(c["condition"], depth + 1),
                    expression=_decode(c["expression"], depth + 1),
                    label=c.get("label"),
                )
                for c in raw_cases
            )
            default = _decode(obj["default"], depth + 1) if "default" in obj and obj["default"] is not None else None
            return Piecewise(cases=cases, default=default)

        if node_type == "sum":
            return Sum(tuple(_req_operands(min_len=1)))
        if node_type == "product":
            return Product(tuple(_req_operands(min_len=1)))
        if node_type == "arithmetic_mean":
            return ArithmeticMean(tuple(_req_operands(min_len=1)))
        if node_type == "weighted_mean":
            raw_vals = obj.get("values")
            raw_wts = obj.get("weights")
            if not isinstance(raw_vals, list) or not isinstance(raw_wts, list):
                raise ExpressionSerialisationError("weighted_mean requires 'values' and 'weights' lists")
            if len(raw_vals) > lim.max_arity or len(raw_wts) > lim.max_arity:
                raise ExpressionSecurityError(f"weighted_mean arity exceeds limit ({lim.max_arity})")
            return WeightedMean(
                values=tuple(_decode(v, depth + 1) for v in raw_vals),
                weights=tuple(_decode(w, depth + 1) for w in raw_wts),
            )

        if node_type == "terminal_observation":
            obs_date = date.fromisoformat(obj["observation_date"]) if obj.get("observation_date") else None
            return TerminalObservation(
                reference=obj["reference"],
                observation_date=obs_date,
                expected_unit=obj.get("unit"),
            )
        if node_type == "historical_observation":
            obs_date = date.fromisoformat(obj["observation_date"]) if obj.get("observation_date") else None
            return HistoricalObservation(
                reference=obj["reference"],
                offset=obj.get("offset", 0),
                observation_date=obs_date,
                expected_unit=obj.get("unit"),
            )
        if node_type == "path_maximum":
            return PathMaximum(reference=obj["reference"], expected_unit=obj.get("unit"))
        if node_type == "path_minimum":
            return PathMinimum(reference=obj["reference"], expected_unit=obj.get("unit"))
        if node_type == "observation_count":
            return ObservationCount(reference=obj["reference"])

        if node_type == "quantity_conversion":
            return QuantityConversion(_decode(obj["operand"], depth + 1), target_unit=obj["target_unit"])
        if node_type == "currency_conversion":
            fx_rate = _decode(obj["fx_rate"], depth + 1) if "fx_rate" in obj and obj["fx_rate"] is not None else None
            return CurrencyConversion(
                _decode(obj["operand"], depth + 1),
                target_currency=obj["target_currency"],
                fx_reference=obj.get("fx_reference"),
                fx_rate=fx_rate,
            )
        if node_type == "registered_function":
            raw_args = obj.get("arguments", [])
            if not isinstance(raw_args, list):
                raise ExpressionSerialisationError("registered_function 'arguments' must be a list")
            if len(raw_args) > lim.max_arity:
                raise ExpressionSecurityError(f"registered_function arity exceeds limit ({lim.max_arity})")
            return RegisteredFunction(obj["name"], tuple(_decode(a, depth + 1) for a in raw_args))

        raise ExpressionSecurityError(f"Unhandled node type: {node_type!r}")

    try:
        return _decode(root_dict, 1)
    except KeyError as exc:
        raise ExpressionSerialisationError(f"Missing required field {exc} in expression payload") from exc
