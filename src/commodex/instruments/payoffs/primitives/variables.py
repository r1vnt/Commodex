"""Named variable primitive nodes resolving unit-aware observations or parameters (Section 5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from .dimensional import convert_dimensional_value, validate_unit_string
from .types import DimensionalValue, PrimitiveEvaluationError, PrimitiveNode, _exact_decimal

__all__ = (
    "Variable",
    "variable",
)


def _lookup_env(env: Mapping[str, Any] | Any, name: str) -> Any:
    if env is None:
        raise PrimitiveEvaluationError(f"Missing evaluation environment for variable {name!r}")
    if isinstance(env, Mapping):
        if name not in env or env[name] is None:
            raise PrimitiveEvaluationError(f"Unresolved required variable {name!r}")
        return env[name]
    # Support PayoffContext directly
    if hasattr(env, "get_observation_value") and callable(env.get_observation_value):
        val, resolved, _ = env.get_observation_value(name)
        if resolved:
            return val
    if hasattr(env, "contractual_parameters") and env.contractual_parameters is not None:
        p_val = env.contractual_parameters.get(name, None)
        if p_val is not None:
            return p_val
    raise PrimitiveEvaluationError(f"Unresolved required variable {name!r}")


@dataclass(frozen=True, slots=True)
class Variable(PrimitiveNode):
    """Named variable referencing an observation or contractual parameter."""

    name: str
    expected_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        if self.expected_unit is not None:
            u = _text(self.expected_unit, "expected_unit")
            validate_unit_string(u)
            object.__setattr__(self, "expected_unit", u)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        raw = _lookup_env(env, self.name)
        if isinstance(raw, DimensionalValue):
            dv = raw
        elif hasattr(raw, "value") and hasattr(raw, "unit") and not isinstance(raw, (Decimal, int, str)):
            # Interoperate with ObservationValue / PathPoint / PhysicalQuantity
            inner = raw.value
            u = raw.unit or "1"
            dv = DimensionalValue(_exact_decimal(inner, self.name), unit=u)
        else:
            dv = DimensionalValue(_exact_decimal(raw, self.name), unit=self.expected_unit or "1")

        if self.expected_unit is not None and dv.unit != self.expected_unit:
            dv = convert_dimensional_value(dv, self.expected_unit)
        return dv

    def required_variables(self) -> frozenset[str]:
        return frozenset({self.name})

    def to_symbolic(self) -> str:
        return self.name if self.expected_unit is None else f"{self.name}[{self.expected_unit}]"


def variable(name: str, expected_unit: str | None = None) -> Variable:
    """Create a named :class:`Variable` primitive."""
    return Variable(name=name, expected_unit=expected_unit)
