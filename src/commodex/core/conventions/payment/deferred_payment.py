"""Contractually agreed deferred payment conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .payment_lags import PaymentLagRule

__all__ = ["DeferredPaymentRule"]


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
class DeferredPaymentRule:
    """Contractual deferred payment terms with optional financing interest terms."""

    deferral_lag: PaymentLagRule
    interest_bearing: bool = False
    annual_rate: Decimal | None = None
    benchmark_rate_id: str | None = None
    day_count_basis: str | None = None
    requires_credit_support: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.deferral_lag, PaymentLagRule):
            raise TypeError("deferral_lag must be a PaymentLagRule")
        if self.deferral_lag.days <= 0 and self.deferral_lag.day_of_month is None:
            raise ValueError("DeferredPaymentRule requires a positive deferral lag")
        if type(self.interest_bearing) is not bool or type(self.requires_credit_support) is not bool:
            raise TypeError("interest_bearing and requires_credit_support must be bools")
        if self.annual_rate is not None:
            object.__setattr__(self, "annual_rate", _decimal(self.annual_rate, "annual_rate"))
        object.__setattr__(
            self, "benchmark_rate_id", _opt_text(self.benchmark_rate_id, "benchmark_rate_id")
        )
        object.__setattr__(
            self, "day_count_basis", _opt_text(self.day_count_basis, "day_count_basis")
        )
        if self.interest_bearing and self.annual_rate is None and self.benchmark_rate_id is None:
            raise ValueError(
                "interest_bearing deferred payment requires annual_rate or benchmark_rate_id"
            )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
