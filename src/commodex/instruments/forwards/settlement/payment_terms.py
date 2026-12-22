"""When a forward payment falls due: against documents, after delivery, after inspection, in advance.

The payment conditions and documentary rules are the shared ones Spot uses;
this module adds the forward's payment lag and works out the due date from
the date the triggering event actually happened. Until it happens the
payment has no due date and names what it waits for.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from ....core.calendar.business_days import add_business_days
from ....core.conventions.payment.documentary import CashAgainstDocumentsRule
from ...base.payment_terms import PaymentCondition, SettlementConditions
from ..exceptions import ForwardValidationError

__all__ = ["ForwardPaymentTerms", "PaymentCondition", "PaymentTriggers", "SettlementConditions"]

_TRIGGER = {
    PaymentCondition.AGAINST_DELIVERY: "delivered_on",
    PaymentCondition.DELIVERY_VERSUS_PAYMENT: "delivered_on",
    PaymentCondition.AFTER_DELIVERY: "delivered_on",
    PaymentCondition.DOCUMENTS: "documents_on",
    PaymentCondition.INSPECTION: "inspected_on",
    PaymentCondition.ACCEPTANCE: "accepted_on",
    PaymentCondition.INVOICE: "invoiced_on",
}

_EVENT = {"delivered_on": "delivery", "documents_on": "documents", "inspected_on": "inspection",
          "accepted_on": "acceptance", "invoiced_on": "invoice"}


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentTriggers:
    """Dates the triggering events happened; ``None`` means not yet."""

    delivered_on: date | None = None
    documents_on: date | None = None
    inspected_on: date | None = None
    accepted_on: date | None = None
    invoiced_on: date | None = None

    def __post_init__(self):
        for name in ("delivered_on", "documents_on", "inspected_on", "accepted_on", "invoiced_on"):
            value = getattr(self, name)
            if value is not None and type(value) is not date:
                raise ForwardValidationError(f"{name} must be a date")


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPaymentTerms:
    """``lag_days`` after the trigger; business days when a calendar is given.

    Advance and unconditional payments fall on ``fixed_date``. Documentary
    payments take their lag from the documents rule unless one is given here.
    """

    condition: PaymentCondition
    lag_days: int | None = None
    calendar: object | None = None
    documents: CashAgainstDocumentsRule | None = None
    fixed_date: date | None = None

    def __post_init__(self):
        object.__setattr__(self, "condition", PaymentCondition(self.condition))
        SettlementConditions(condition=self.condition, documents=self.documents)  # validates the documents rule
        if self.lag_days is not None and (type(self.lag_days) is not int or self.lag_days < 0):
            raise ForwardValidationError("lag_days must be a non-negative whole number")
        if self.condition in (PaymentCondition.ADVANCE, PaymentCondition.UNCONDITIONAL):
            if type(self.fixed_date) is not date:
                raise ForwardValidationError(f"A {self.condition.value} payment needs its fixed date")
        elif self.fixed_date is not None:
            raise ForwardValidationError("Only advance or unconditional payments have a fixed date")

    @property
    def conditions(self) -> SettlementConditions:
        return SettlementConditions(condition=self.condition, documents=self.documents)

    @property
    def trigger(self) -> str | None:
        return _TRIGGER.get(self.condition)

    @property
    def lag(self) -> int:
        if self.lag_days is not None:
            return self.lag_days
        return self.documents.payment_lag_business_days if self.documents else 0

    def due_date(self, triggers: PaymentTriggers = PaymentTriggers()) -> date | None:
        if self.trigger is None:
            return self.fixed_date
        start = getattr(triggers, self.trigger)
        if start is None:
            return None
        if self.calendar is not None:
            return add_business_days(start, self.lag, self.calendar)
        return start + timedelta(days=self.lag)

    def waiting_for(self, triggers: PaymentTriggers = PaymentTriggers()) -> tuple[str, ...]:
        if self.trigger is None or getattr(triggers, self.trigger) is not None:
            return ()
        return (_EVENT[self.trigger],)
