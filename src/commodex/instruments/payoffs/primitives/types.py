"""Core immutable unit-aware value types and composable AST node base for payoff primitives (Section 5)."""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..exceptions import (
    PayoffError, PayoffDimensionError, PayoffDomainError, PayoffEvaluationError,
    NonFinitePayoffError, PayoffDivisionByZeroError,
)

__all__ = (
    "PrimitiveError",
    "DimensionalError",
    "PrimitiveDomainError",
    "PrimitiveEvaluationError",
    "DimensionalValue",
    "BooleanValue",
    "PrimitiveNode",
)


class PrimitiveError(PayoffError, ValueError):
    """Base error for mathematical payoff primitive operations."""


class DimensionalError(PayoffDimensionError, PrimitiveError):
    """Raised when an operation receives incompatible or disallowed physical/currency dimensions."""


class PrimitiveDomainError(PayoffDomainError, PrimitiveError):
    """Raised when a mathematical operation is evaluated outside its valid domain (e.g. ln(<=0), div by 0)."""


class NonFinitePrimitiveError(NonFinitePayoffError, PrimitiveDomainError):
    """Non-finite input at a contractual arithmetic boundary."""


class PrimitiveDivisionByZeroError(PayoffDivisionByZeroError, PrimitiveDomainError):
    """A zero denominator in a dimensional calculation."""


class PrimitiveEvaluationError(PayoffEvaluationError, PrimitiveError):
    """Raised when a primitive node cannot be evaluated (e.g. missing required variable)."""


def _exact_decimal(value: Decimal | int | str, name: str = "value") -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise NonFinitePrimitiveError(f"{name} must be finite")
    return dec


def _canonical_unit_str(unit: str | None) -> str:
    if unit is None:
        return "1"
    u = _text(unit, "unit")
    if u in ("dimensionless", ""):
        return "1"
    return u


@dataclass(frozen=True, slots=True)
class DimensionalValue:
    """Immutable exact Decimal paired with a validated Core Units unit string (never strips units)."""

    value: Decimal
    unit: str = "1"

    def __post_init__(self) -> None:
        dec = _exact_decimal(self.value, "value")
        u = _canonical_unit_str(self.unit)
        # Validate unit against Core Units registry
        from .dimensional import validate_unit_string

        validate_unit_string(u)
        object.__setattr__(self, "value", dec)
        object.__setattr__(self, "unit", u)

    @property
    def is_dimensionless(self) -> bool:
        from .dimensional import is_dimensionless_unit

        return is_dimensionless_unit(self.unit)

    def to_unit(self, target_unit: str) -> DimensionalValue:
        from .dimensional import convert_dimensional_value

        return convert_dimensional_value(self, target_unit)

    def to_dict(self) -> dict[str, str]:
        return {"value": format(self.value.normalize(), "f"), "unit": self.unit}

    def __repr__(self) -> str:
        return f"DimensionalValue({self.value!r}, unit={self.unit!r})"


@dataclass(frozen=True, slots=True)
class BooleanValue:
    """Immutable boolean outcome produced by comparison and logical primitives."""

    value: bool

    def __post_init__(self) -> None:
        if not isinstance(self.value, bool):
            raise TypeError("BooleanValue.value must be a bool")

    def __bool__(self) -> bool:
        return self.value


def coerce_dimensional(value: DimensionalValue | Decimal | int | str, *, unit: str = "1") -> DimensionalValue:
    """Coerce a raw Decimal/int/str or existing :class:`DimensionalValue` into a :class:`DimensionalValue`."""
    if isinstance(value, DimensionalValue):
        return value
    return DimensionalValue(_exact_decimal(value, "value"), unit=unit)


def coerce_node(value: PrimitiveNode | DimensionalValue | Decimal | int | str, *, unit: str = "1") -> PrimitiveNode:
    """Wrap raw constants into :class:`Constant` nodes so operators compose cleanly."""
    if isinstance(value, PrimitiveNode):
        return value
    from .constants import Constant

    return Constant(coerce_dimensional(value, unit=unit))


class PrimitiveNode(ABC):
    """Immutable abstract node in a composable, unit-aware payoff primitive tree."""

    @abstractmethod
    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue | BooleanValue:
        """Deterministically evaluate this primitive against ``env``."""

    @abstractmethod
    def required_variables(self) -> frozenset[str]:
        """Return all variable names referenced by this primitive tree."""

    @abstractmethod
    def to_symbolic(self) -> str:
        """Return a deterministic human-readable mathematical representation."""

    def children(self) -> tuple[PrimitiveNode, ...]:
        return ()

    def fingerprint(self) -> str:
        """Deterministic SHA-256 fingerprint of this primitive expression tree."""
        payload = {
            "node_type": type(self).__name__,
            "symbolic": self.to_symbolic(),
            "variables": sorted(self.required_variables()),
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def __add__(self, other: PrimitiveNode | DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Add

        return Add(self, coerce_node(other))

    def __radd__(self, other: DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Add

        return Add(coerce_node(other), self)

    def __sub__(self, other: PrimitiveNode | DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Subtract

        return Subtract(self, coerce_node(other))

    def __rsub__(self, other: DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Subtract

        return Subtract(coerce_node(other), self)

    def __mul__(self, other: PrimitiveNode | DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Multiply

        return Multiply(self, coerce_node(other))

    def __rmul__(self, other: DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Multiply

        return Multiply(coerce_node(other), self)

    def __truediv__(self, other: PrimitiveNode | DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Divide

        return Divide(self, coerce_node(other))

    def __rtruediv__(self, other: DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .arithmetic import Divide

        return Divide(coerce_node(other), self)

    def __neg__(self) -> PrimitiveNode:
        from .arithmetic import Negate

        return Negate(self)

    def __pow__(self, other: PrimitiveNode | DimensionalValue | Decimal | int | str) -> PrimitiveNode:
        from .powers import Power

        return Power(self, coerce_node(other))
