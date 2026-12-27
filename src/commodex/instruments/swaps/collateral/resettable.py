"""Resettable swaps: the swap's value is settled on agreed reset dates and its fixed price reset.

A resettable (mark-to-market reset) swap pays its supplied value on each
reset date, then continues at a new fixed price. Both the value and the new
price are supplied by the valuation agent; this module checks them against
the agreed reset terms and turns a triggered reset into a dated payment.
A reset that the threshold does not trigger pays nothing and leaves the
price unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...base.parties import PartyRole
from ..exceptions import SwapValidationError
from ..identifiers import CurrencyCode

__all__ = ["ResetOutcome", "ResetRecord", "ResetTerms", "apply_reset"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ResetTerms:
    """The agreed reset dates, currency and an optional trigger threshold on the absolute value."""

    reset_dates: tuple[date, ...]
    currency: CurrencyCode
    threshold: Decimal | None = None  # a reset happens only when the value reaches this amount
    payment_lag_days: int = 0

    def __post_init__(self):
        dates = tuple(self.reset_dates)
        if not dates or any(type(d) is not date for d in dates):
            raise SwapValidationError("A resettable swap states its reset dates")
        if list(dates) != sorted(set(dates)):
            raise SwapValidationError("Reset dates are distinct and in order")
        object.__setattr__(self, "reset_dates", dates)
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if self.threshold is not None:
            if isinstance(self.threshold, (bool, float)):
                raise SwapValidationError("A reset threshold is exact")
            object.__setattr__(self, "threshold", Decimal(str(self.threshold)))
            if self.threshold < 0:
                raise SwapValidationError("A reset threshold is positive")
        if isinstance(self.payment_lag_days, bool) or not isinstance(self.payment_lag_days, int) \
                or self.payment_lag_days < 0:
            raise SwapValidationError("payment_lag_days is a non-negative int")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResetRecord:
    """A supplied reset: the value settled, who pays it, the new fixed price and who determined them."""

    reset_date: date
    amount: Decimal  # positive, from payer to receiver
    payer: PartyRole
    receiver: PartyRole
    currency: CurrencyCode
    new_fixed_price: Decimal | None
    source: str
    received_at: datetime

    def __post_init__(self):
        object.__setattr__(self, "payer", PartyRole(self.payer))
        object.__setattr__(self, "receiver", PartyRole(self.receiver))
        if self.payer is self.receiver:
            raise SwapValidationError("A reset is paid from one party to the other")
        for name in ("amount", "new_fixed_price"):
            value = getattr(self, name)
            if value is None:
                continue
            if isinstance(value, (bool, float)):
                raise SwapValidationError(f"{name} is exact")
            object.__setattr__(self, name, Decimal(str(value)))
        if self.amount < 0:
            raise SwapValidationError("State a reset amount as positive, from its payer to its receiver")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if not isinstance(self.received_at, datetime) or self.received_at.utcoffset() is None:
            raise SwapValidationError("received_at must be a timezone-aware datetime")
        if not isinstance(self.source, str) or not self.source.strip():
            raise SwapValidationError("A reset names who determined it")


@dataclass(frozen=True, slots=True, kw_only=True)
class ResetOutcome:
    record: ResetRecord
    triggered: bool
    payment_date: date | None  # None when not triggered
    new_fixed_price: Decimal | None  # None when not triggered: the price is unchanged


def apply_reset(terms: ResetTerms, record: ResetRecord) -> ResetOutcome:
    """Check ``record`` against ``terms`` and say whether it pays and resets the price."""
    if record.reset_date not in terms.reset_dates:
        raise SwapValidationError(f"{record.reset_date} is not an agreed reset date")
    if record.currency != terms.currency:
        raise SwapValidationError(f"The reset is in {record.currency}; the terms reset in {terms.currency}")
    triggered = terms.threshold is None or record.amount >= terms.threshold
    if triggered and record.new_fixed_price is None:
        raise SwapValidationError("A triggered reset states the new fixed price")
    from datetime import timedelta
    return ResetOutcome(record=record, triggered=triggered,
                        payment_date=record.reset_date + timedelta(days=terms.payment_lag_days) if triggered else None,
                        new_fixed_price=record.new_fixed_price if triggered else None)
