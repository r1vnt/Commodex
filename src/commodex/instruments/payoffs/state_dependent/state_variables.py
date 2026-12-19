"""Declarative typed state variable schemas covering commodity payoff families (Section 31.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal

__all__ = (
    "StateVariableKind",
    "StateVariableSpec",
    "StateVariableSchema",
)


class StateVariableKind(StrEnum):
    """Canonical mathematical state variable categories from Section 31.2."""

    RUNNING_WEIGHTED_SUM = "running_weighted_sum"  # Asian option
    TRIGGER_HISTORY = "trigger_history"  # Barrier / autocallable
    RUNNING_EXTREMA = "running_extrema"  # Lookback
    CUMULATIVE_QUANTITY = "cumulative_quantity"  # Swing / take-or-pay / accumulator
    INVENTORY_LEVEL = "inventory_level"  # Storage
    REMAINING_TARGET = "remaining_target"  # Target redemption (TARN)
    UNPAID_COUPON = "unpaid_coupon"  # Memory coupon
    EXERCISE_COUNT = "exercise_count"  # Multiple exercise / swing
    TERMINATION_FLAG = "termination_flag"  # Early termination
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True, kw_only=True)
class StateVariableSpec:
    """Declaration of a single mathematical state variable with optional bounds and unit."""

    name: str
    kind: StateVariableKind
    initial_value: Decimal | bool | str | None = None
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    unit: str | None = None
    currency: str | None = None
    required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        k = self.kind if isinstance(self.kind, StateVariableKind) else StateVariableKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        lo = _exact_decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        hi = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"StateVariableSpec {self.name!r}: lower_bound ({lo}) > upper_bound ({hi})")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)

    def check_value(self, value: Any) -> tuple[str, ...]:
        issues: list[str] = []
        if value is None:
            if self.required:
                issues.append(f"State variable {self.name!r} is missing")
            return tuple(issues)
        if self.lower_bound is not None or self.upper_bound is not None:
            dec = _exact_decimal(value, self.name)
            if self.lower_bound is not None and dec < self.lower_bound:
                issues.append(f"State variable {self.name!r}={dec} below lower_bound ({self.lower_bound})")
            if self.upper_bound is not None and dec > self.upper_bound:
                issues.append(f"State variable {self.name!r}={dec} exceeds upper_bound ({self.upper_bound})")
        return tuple(issues)


@dataclass(frozen=True, slots=True, kw_only=True)
class StateVariableSchema:
    """Ordered collection of :class:`StateVariableSpec` defining a payoff's mathematical state space."""

    schema_id: str
    variables: tuple[StateVariableSpec, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "schema_id", _text(self.schema_id, "schema_id"))
        vs = tuple(self.variables)
        seen: set[str] = set()
        for v in vs:
            if not isinstance(v, StateVariableSpec):
                raise TypeError("variables must contain StateVariableSpec instances")
            if v.name in seen:
                raise ValueError(f"Duplicate state variable name {v.name!r}")
            seen.add(v.name)
        object.__setattr__(self, "variables", vs)

    def initial_values(self) -> dict[str, Any]:
        return {v.name: v.initial_value for v in self.variables if v.initial_value is not None}

    def validate_values(self, values: Mapping[str, Any]) -> tuple[str, ...]:
        issues: list[str] = []
        for v in self.variables:
            issues.extend(v.check_value(values.get(v.name)))
        return tuple(issues)
