"""Contractual additive quality penalty rules for off-specification attributes."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "QualityPenaltyRule",
    "evaluate_quality_penalty",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = False,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


@dataclass(frozen=True, slots=True)
class QualityPenaltyRule:
    """Contractual price deduction (returned as a non-positive value) when quality breaches a threshold.

    ``penalise_above=True`` penalises values above ``threshold`` (e.g., excess
    sulphur, ash, moisture, silica, arsenic). ``penalise_above=False`` penalises
    values below ``threshold`` (e.g., low calorific value, low Fe %, low protein %).
    """

    threshold: Decimal
    rate_per_step: Decimal
    step_size: Decimal = Decimal(1)
    penalise_above: bool = True
    max_penalty: Decimal | None = None
    adjustment_unit: str = "currency/unit"
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "threshold", _decimal(self.threshold, "threshold", allow_negative=True))
        object.__setattr__(self, "rate_per_step", _decimal(self.rate_per_step, "rate_per_step"))
        object.__setattr__(
            self, "step_size", _decimal(self.step_size, "step_size", allow_zero=False)
        )
        if type(self.penalise_above) is not bool:
            raise TypeError("penalise_above must be a bool")
        if self.max_penalty is not None:
            object.__setattr__(self, "max_penalty", _decimal(self.max_penalty, "max_penalty"))
        object.__setattr__(self, "adjustment_unit", _text(self.adjustment_unit, "adjustment_unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def evaluate_quality_penalty(
    rule: QualityPenaltyRule,
    measured_value: Decimal | int,
) -> Decimal:
    """Return the signed quality penalty (``<= 0``) for ``measured_value``."""
    if not isinstance(rule, QualityPenaltyRule):
        raise TypeError("rule must be a QualityPenaltyRule")
    m = _decimal(measured_value, "measured_value", allow_negative=True)
    breach = (m - rule.threshold) if rule.penalise_above else (rule.threshold - m)
    if breach <= 0:
        return Decimal(0)
    magnitude = (breach / rule.step_size) * rule.rate_per_step
    if rule.max_penalty is not None:
        magnitude = min(magnitude, rule.max_penalty)
    return -magnitude
