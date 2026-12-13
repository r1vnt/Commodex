"""Contractual additive quality premium rules for superior specification attributes."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "QualityPremiumRule",
    "evaluate_quality_premium",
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
class QualityPremiumRule:
    """Non-negative additive price premium triggered when quality exceeds a threshold.

    ``higher_is_better=True`` applies when higher values earn a premium (e.g.,
    iron content Fe %, protein %, calorific value, API gravity).
    ``higher_is_better=False`` applies when lower values earn a premium (e.g.,
    lower sulphur %, lower moisture %, lower ash %).
    """

    threshold: Decimal
    rate_per_step: Decimal
    step_size: Decimal = Decimal(1)
    higher_is_better: bool = True
    max_premium: Decimal | None = None
    adjustment_unit: str = "currency/unit"
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "threshold", _decimal(self.threshold, "threshold", allow_negative=True))
        object.__setattr__(self, "rate_per_step", _decimal(self.rate_per_step, "rate_per_step"))
        object.__setattr__(
            self, "step_size", _decimal(self.step_size, "step_size", allow_zero=False)
        )
        if type(self.higher_is_better) is not bool:
            raise TypeError("higher_is_better must be a bool")
        if self.max_premium is not None:
            object.__setattr__(self, "max_premium", _decimal(self.max_premium, "max_premium"))
        object.__setattr__(self, "adjustment_unit", _text(self.adjustment_unit, "adjustment_unit"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def evaluate_quality_premium(
    rule: QualityPremiumRule,
    measured_value: Decimal | int,
) -> Decimal:
    """Return the non-negative additive premium for ``measured_value``."""
    if not isinstance(rule, QualityPremiumRule):
        raise TypeError("rule must be a QualityPremiumRule")
    m = _decimal(measured_value, "measured_value", allow_negative=True)
    advantage = (m - rule.threshold) if rule.higher_is_better else (rule.threshold - m)
    if advantage <= 0:
        return Decimal(0)
    premium = (advantage / rule.step_size) * rule.rate_per_step
    if rule.max_premium is not None:
        return min(premium, rule.max_premium)
    return premium
