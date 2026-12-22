"""Absolute contractual periods supplementary to trade, effective and maturity dates."""

from dataclasses import dataclass, replace
from datetime import date, datetime

from ....core.calendar.periods.types import PricingPeriod
from ....core.calendar.types import DateRange, TimeInterval, UTCTimestamp
from ..exceptions import ForwardValidationError
from .delivery_periods import delivery_dates


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPeriods:
    delivery: PricingPeriod | None = None
    pricing: PricingPeriod | None = None
    forward_start: date | None = None
    fixing_dates: tuple[date, ...] = ()
    final_price_determination: date | None = None
    nomination_deadlines: tuple[datetime, ...] = ()
    notice_periods: tuple[DateRange | TimeInterval, ...] = ()
    quantity_finalisation: date | None = None
    payment_dates: tuple[date, ...] = ()
    final_settlement: date | None = None

    def __post_init__(self):
        for name in ("delivery", "pricing"):
            period = getattr(self, name)
            if period is not None and (not isinstance(period, PricingPeriod)
                                       or period.purpose != name or period.profile is None):
                raise ForwardValidationError(f"Expected a resolved Calendar {name} period")
        for name in ("fixing_dates", "payment_dates", "notice_periods"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if any(type(d) is not date for d in (*self.fixing_dates, *self.payment_dates)) or any(
            d is not None and type(d) is not date for d in (
                self.forward_start, self.final_price_determination, self.quantity_finalisation,
                self.final_settlement)
        ):
            raise ForwardValidationError("Expected contractual dates")
        if any(not isinstance(p, (DateRange, TimeInterval)) for p in self.notice_periods):
            raise ForwardValidationError("Expected Calendar notice windows")
        object.__setattr__(self, "nomination_deadlines",
                           tuple(UTCTimestamp(d).value for d in self.nomination_deadlines))

    def project_delivery(self, terms):
        if self.delivery is None:
            return terms
        start, end = delivery_dates(self.delivery)
        if terms.delivery_start not in (None, start) or terms.delivery_end not in (None, end):
            raise ForwardValidationError("Conflicting delivery dates and period")
        return replace(terms, delivery_start=start, delivery_end=end)

    def parameters(self):
        """Include intraday boundaries and Calendar identities in the Base definition."""
        def window(p):
            if isinstance(p, DateRange):
                return p.start.isoformat(), p.end.isoformat()
            return p.start.value.isoformat(), p.end.value.isoformat()

        return {
            "delivery": (self.delivery.period_id, *window(self.delivery)) if self.delivery else None,
            "pricing": (self.pricing.period_id, *window(self.pricing)) if self.pricing else None,
            "forward_start": self.forward_start,
            "fixing_dates": self.fixing_dates,
            "final_price_determination": self.final_price_determination,
            "nomination_deadlines": tuple(d.isoformat() for d in self.nomination_deadlines),
            "notice_periods": tuple(map(window, self.notice_periods)),
            "quantity_finalisation": self.quantity_finalisation,
            "payment_dates": self.payment_dates,
            "final_settlement": self.final_settlement,
        }
