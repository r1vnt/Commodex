"""Floating, index-linked, and lagged-index contractual pricing rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .pricing_windows import PricingWindowRule

__all__ = [
    "FloatingPriceRule",
    "FloatingReferenceInput",
    "evaluate_floating_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class FloatingPriceRule:
    """Contractual rule for floating, index-linked, or lagged-index pricing."""

    benchmark_id: str
    currency: str
    price_unit: str
    multiplier: Decimal = Decimal(1)
    lag_periods: int = 0
    is_index_linked: bool = False
    window_rule: PricingWindowRule | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        object.__setattr__(
            self, "multiplier", _decimal(self.multiplier, "multiplier", allow_zero=False)
        )
        _exact_int(self.lag_periods, "lag_periods", allow_negative=False)
        _exact_bool(self.is_index_linked, "is_index_linked")
        if self.window_rule is not None and not isinstance(self.window_rule, PricingWindowRule):
            raise TypeError("window_rule must be a PricingWindowRule")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class FloatingReferenceInput:
    """Observed external benchmark or index price supplied for floating evaluation."""

    benchmark_id: str
    price: Decimal
    observation_date: date | None = None
    reference_period_label: str | None = None
    lag_periods_applied: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "price", _decimal(self.price, "price"))
        if self.observation_date is not None:
            _exact_date(self.observation_date, "observation_date")
        object.__setattr__(
            self,
            "reference_period_label",
            _opt_text(self.reference_period_label, "reference_period_label"),
        )
        _exact_int(self.lag_periods_applied, "lag_periods_applied", allow_negative=False)


def evaluate_floating_price(
    rule: FloatingPriceRule,
    reference: FloatingReferenceInput,
) -> Decimal:
    """Evaluate a floating, index-linked, or lagged-index price rule against an observation."""
    if not isinstance(rule, FloatingPriceRule):
        raise TypeError("rule must be a FloatingPriceRule")
    if not isinstance(reference, FloatingReferenceInput):
        raise TypeError("reference must be a FloatingReferenceInput")
    if reference.benchmark_id != rule.benchmark_id:
        raise ValueError(
            f"Reference benchmark {reference.benchmark_id!r} does not match rule benchmark "
            f"{rule.benchmark_id!r}"
        )
    if rule.lag_periods > 0 and reference.lag_periods_applied != rule.lag_periods:
        raise ValueError(
            f"Lagged index rule requires lag_periods={rule.lag_periods}, "
            f"got lag_periods_applied={reference.lag_periods_applied}"
        )
    return reference.price * rule.multiplier
