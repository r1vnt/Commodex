"""Variable quantities: a contractual range, and the quantity determined within it.

A variable quantity stays unresolved until a determination (an election, a
nomination or a measurement) is supplied. It is never defaulted to the
minimum, maximum or midpoint behind the caller's back.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount

__all__ = [
    "QuantityRange",
    "VariableQuantity",
    "VariableQuantityStatus",
    "determine_quantity",
]


@dataclass(frozen=True, slots=True)
class QuantityRange:
    """Inclusive contractual limits ``[minimum, maximum]`` in one unit, with an optional step."""

    minimum: QuantityAmount
    maximum: QuantityAmount
    step: QuantityAmount | None = None

    def __post_init__(self):
        for name in ("minimum", "maximum"):
            if not isinstance(getattr(self, name), QuantityAmount):
                raise ForwardValidationError(f"{name} must be a QuantityAmount")
        if self.maximum.unit != self.minimum.unit:
            raise ForwardValidationError("Range limits must use the same unit")
        if self.minimum.magnitude < 0 or self.maximum.magnitude < self.minimum.magnitude:
            raise ForwardValidationError("A quantity range needs 0 <= minimum <= maximum")
        if self.step is not None:
            if not isinstance(self.step, QuantityAmount) or self.step.unit != self.minimum.unit:
                raise ForwardValidationError("The step must be a QuantityAmount in the range's unit")
            if self.step.magnitude <= 0:
                raise ForwardValidationError("The step must be positive")

    @property
    def unit(self) -> str:
        return self.minimum.unit

    def violation(self, amount: QuantityAmount) -> str | None:
        """Why ``amount`` is not allowed, or ``None`` if it is."""
        if not isinstance(amount, QuantityAmount):
            return "not a QuantityAmount"
        if amount.unit != self.unit:
            return f"unit {amount.unit} is not the range's unit {self.unit}"
        if amount.magnitude < self.minimum.magnitude:
            return f"below the minimum {self.minimum.magnitude} {self.unit}"
        if amount.magnitude > self.maximum.magnitude:
            return f"above the maximum {self.maximum.magnitude} {self.unit}"
        if self.step is not None and (amount.magnitude - self.minimum.magnitude) % self.step.magnitude:
            return f"not a whole number of {self.step.magnitude} {self.unit} steps above the minimum"
        return None

    def contains(self, amount: QuantityAmount) -> bool:
        return self.violation(amount) is None

    def check(self, amount: QuantityAmount) -> QuantityAmount:
        reason = self.violation(amount)
        if reason is not None:
            raise ForwardValidationError(f"Quantity outside the contractual range: {reason}")
        return amount


class VariableQuantityStatus(str, Enum):
    UNRESOLVED = "unresolved"
    DETERMINED = "determined"


@dataclass(frozen=True, slots=True)
class VariableQuantity:
    """A quantity within ``limits``; ``determined`` is ``None`` until a determination is supplied."""

    limits: QuantityRange
    determined: QuantityAmount | None = None
    source: str = ""

    def __post_init__(self):
        if not isinstance(self.limits, QuantityRange):
            raise ForwardValidationError("limits must be a QuantityRange")
        if self.determined is not None:
            self.limits.check(self.determined)
            object.__setattr__(self, "source", _text(self.source, "source"))

    @property
    def status(self) -> VariableQuantityStatus:
        if self.determined is None:
            return VariableQuantityStatus.UNRESOLVED
        return VariableQuantityStatus.DETERMINED

    @property
    def bounds(self) -> tuple[QuantityAmount, QuantityAmount]:
        """The possible quantity: the determined value twice, or the contractual limits."""
        if self.determined is not None:
            return self.determined, self.determined
        return self.limits.minimum, self.limits.maximum

    def require(self) -> QuantityAmount:
        if self.determined is None:
            raise ForwardValidationError("The variable quantity has not been determined yet")
        return self.determined


def determine_quantity(limits: QuantityRange, amount: QuantityAmount, *, source: str) -> VariableQuantity:
    """Fix a variable quantity at ``amount``, checked against the contractual limits."""
    return VariableQuantity(limits, amount, source)
