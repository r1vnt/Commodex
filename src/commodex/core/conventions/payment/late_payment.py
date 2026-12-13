"""Contractual late-payment grace period and default interest conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from ..enums import RoundingMode
from ..settlement.rounding import round_decimal
from .enums import LatePaymentInterestBasis

__all__ = [
    "LatePaymentRule",
    "late_payment_charge",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite() or result < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return result


@dataclass(frozen=True, slots=True)
class LatePaymentRule:
    """Contractual late-payment grace period, default rate, and day-count reference."""

    interest_basis: LatePaymentInterestBasis | str = LatePaymentInterestBasis.SIMPLE
    grace_period_days: int = 0
    annual_rate: Decimal | None = None
    benchmark_rate_id: str | None = None
    spread_bps: Decimal = Decimal(0)
    fixed_fee: Decimal | None = None
    day_count_basis: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        basis = LatePaymentInterestBasis(self.interest_basis)
        object.__setattr__(self, "interest_basis", basis)
        if (
            isinstance(self.grace_period_days, bool)
            or not isinstance(self.grace_period_days, int)
            or self.grace_period_days < 0
        ):
            raise ValueError("grace_period_days must be a non-negative integer")
        if self.annual_rate is not None:
            object.__setattr__(self, "annual_rate", _decimal(self.annual_rate, "annual_rate"))
        object.__setattr__(
            self, "benchmark_rate_id", _opt_text(self.benchmark_rate_id, "benchmark_rate_id")
        )
        object.__setattr__(self, "spread_bps", _decimal(self.spread_bps, "spread_bps"))
        if self.fixed_fee is not None:
            object.__setattr__(self, "fixed_fee", _decimal(self.fixed_fee, "fixed_fee"))
        object.__setattr__(
            self, "day_count_basis", _opt_text(self.day_count_basis, "day_count_basis")
        )
        if basis is LatePaymentInterestBasis.FIXED_FEE and self.fixed_fee is None:
            raise ValueError("FIXED_FEE late payment rule requires fixed_fee")
        if basis in {LatePaymentInterestBasis.SIMPLE, LatePaymentInterestBasis.COMPOUND}:
            if self.annual_rate is None and self.benchmark_rate_id is None:
                raise ValueError(
                    "Interest-based late payment rule requires annual_rate or benchmark_rate_id"
                )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def late_payment_charge(
    rule: LatePaymentRule,
    *,
    overdue_amount: Decimal | int,
    year_fraction: Decimal = Decimal(0),
    benchmark_annual_rate: Decimal | None = None,
    decimal_places: int | None = 2,
    rounding_mode: RoundingMode | str = RoundingMode.HALF_UP,
) -> Decimal:
    """Compute a simple or fixed-fee late-payment charge using an externally supplied ``year_fraction``."""
    if not isinstance(rule, LatePaymentRule):
        raise TypeError("rule must be a LatePaymentRule")
    principal = _decimal(overdue_amount, "overdue_amount")
    yf = _decimal(year_fraction, "year_fraction")
    basis = cast(LatePaymentInterestBasis, rule.interest_basis)

    if basis is LatePaymentInterestBasis.FIXED_FEE:
        assert rule.fixed_fee is not None
        raw = rule.fixed_fee
    elif basis is LatePaymentInterestBasis.SIMPLE:
        if rule.annual_rate is not None:
            rate = rule.annual_rate + rule.spread_bps * Decimal("0.0001")
        else:
            if benchmark_annual_rate is None:
                raise ValueError("benchmark_annual_rate is required for benchmark-indexed late interest")
            rate = _decimal(benchmark_annual_rate, "benchmark_annual_rate") + rule.spread_bps * Decimal("0.0001")
        raw = principal * rate * yf
    else:
        raise ValueError(
            "Compound late-payment interest requires explicit compounding schedule evaluation"
        )

    if decimal_places is not None:
        return round_decimal(raw, mode=rounding_mode, decimal_places=decimal_places)
    return raw
