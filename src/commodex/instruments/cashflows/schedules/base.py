"""Base scheduling types, payment triggers, payment conventions, and separated date bundles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...specifications.identifiers import _text
from ..money import _exact_decimal

__all__ = (
    "PaymentTrigger",
    "PaymentConventionKind",
    "TriggerEventDates",
    "ScheduleDateBundle",
    "ScheduledCashFlowEntry",
    "CashFlowSchedule",
)


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be a datetime.date (got {type(value).__name__})")
    return value


class PaymentTrigger(StrEnum):
    """Contractual anchor or event relative to which a payment date is determined."""

    TRADE_DATE = "trade_date"
    CONTRACT_EFFECTIVE_DATE = "contract_effective_date"
    EXERCISE_DATE = "exercise_date"
    EXPIRY_DATE = "expiry_date"
    FINAL_FIXING_DATE = "final_fixing_date"
    PUBLICATION_DATE = "publication_date"
    DELIVERY_COMMENCEMENT = "delivery_commencement"
    DELIVERY_COMPLETION = "delivery_completion"
    BILL_OF_LADING_DATE = "bill_of_lading_date"
    INVOICE_RECEIPT = "invoice_receipt"
    DISCHARGE_COMPLETION = "discharge_completion"
    QUALITY_INSPECTION = "quality_inspection"
    CERTIFICATE_ISSUANCE_OR_TRANSFER = "certificate_issuance_or_transfer"
    REGULATORY_VERIFICATION = "regulatory_verification"
    CONTRACT_ACCEPTANCE = "contract_acceptance"
    MILESTONE_COMPLETION = "milestone_completion"


class PaymentConventionKind(StrEnum):
    """Contractual payment timing and settlement convention."""

    IN_ADVANCE = "in_advance"
    IN_ARREARS = "in_arrears"
    SAME_DAY = "same_day"
    DEFERRED = "deferred"
    PERIODIC = "periodic"
    ON_DELIVERY = "on_delivery"
    AGAINST_DOCUMENTS = "against_documents"
    ON_ACCEPTANCE = "on_acceptance"
    INSTALMENTS = "instalments"
    PROGRESS_PAYMENTS = "progress_payments"
    AFTER_PRICE_PUBLICATION = "after_price_publication"
    WITHIN_WINDOW = "within_window"
    DAY_OF_FOLLOWING_MONTH = "day_of_following_month"
    END_OF_MONTH = "end_of_month"


@dataclass(frozen=True, slots=True)
class TriggerEventDates:
    """Observed dates for contractual payment triggers; missing/None entries remain unresolved."""

    dates: Mapping[PaymentTrigger, date | None] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not isinstance(self.dates, Mapping):
            raise TypeError("TriggerEventDates.dates must be a Mapping")
        cleaned: dict[PaymentTrigger, date | None] = {}
        for k, v in self.dates.items():
            trig = k if isinstance(k, PaymentTrigger) else PaymentTrigger(str(k))
            cleaned[trig] = _opt_date(v, f"trigger_dates[{trig.value}]")
        object.__setattr__(self, "dates", MappingProxyType(cleaned))

    def date_for(self, trigger: PaymentTrigger | str) -> date | None:
        trig = trigger if isinstance(trigger, PaymentTrigger) else PaymentTrigger(str(trigger))
        return self.dates.get(trig)

    def is_resolved(self, trigger: PaymentTrigger | str) -> bool:
        return self.date_for(trigger) is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduleDateBundle:
    """Separated contractual dates for a single scheduled payment.

    Invoice date, pricing date, delivery date, determination date, and payment date are stored
    distinctly because in physical and derivative commodity markets they rarely coincide.
    """

    trade_date: date | None = None
    effective_date: date | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    pricing_date: date | None = None
    determination_date: date | None = None
    publication_date: date | None = None
    invoice_date: date | None = None
    bill_of_lading_date: date | None = None
    trigger: PaymentTrigger | None = None
    trigger_date: date | None = None
    unadjusted_payment_date: date | None = None
    adjusted_payment_date: date | None = None

    def __post_init__(self) -> None:
        for attr in (
            "trade_date",
            "effective_date",
            "delivery_start",
            "delivery_end",
            "pricing_date",
            "determination_date",
            "publication_date",
            "invoice_date",
            "bill_of_lading_date",
            "trigger_date",
            "unadjusted_payment_date",
            "adjusted_payment_date",
        ):
            object.__setattr__(self, attr, _opt_date(getattr(self, attr), attr))
        if self.delivery_start is not None and self.delivery_end is not None and self.delivery_end < self.delivery_start:
            raise ValueError(f"delivery_end ({self.delivery_end}) precedes delivery_start ({self.delivery_start})")
        if self.trigger is not None and not isinstance(self.trigger, PaymentTrigger):
            object.__setattr__(self, "trigger", PaymentTrigger(str(self.trigger)))

    @property
    def is_payment_date_resolved(self) -> bool:
        return self.adjusted_payment_date is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledCashFlowEntry:
    """Single immutable scheduled payment or accrual entry within a :class:`CashFlowSchedule`."""

    entry_id: str
    period_index: int
    dates: ScheduleDateBundle
    convention_kind: PaymentConventionKind = PaymentConventionKind.PERIODIC
    accrual_start: date | None = None
    accrual_end: date | None = None
    year_fraction: Decimal | None = None
    amount: Decimal | None = None
    is_stub: bool = False
    unresolved_trigger: PaymentTrigger | None = None
    unresolved_reason: str | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "entry_id", _text(self.entry_id, "entry_id"))
        if isinstance(self.period_index, bool) or not isinstance(self.period_index, int) or self.period_index < 0:
            raise ValueError(f"period_index must be an int >= 0 (got {self.period_index!r})")
        if not isinstance(self.dates, ScheduleDateBundle):
            raise TypeError("dates must be a ScheduleDateBundle")
        ck = (
            self.convention_kind
            if isinstance(self.convention_kind, PaymentConventionKind)
            else PaymentConventionKind(str(self.convention_kind))
        )
        object.__setattr__(self, "convention_kind", ck)
        a_start = _opt_date(self.accrual_start, "accrual_start")
        a_end = _opt_date(self.accrual_end, "accrual_end")
        if a_start is not None and a_end is not None and a_end < a_start:
            raise ValueError(f"accrual_end ({a_end}) precedes accrual_start ({a_start})")
        object.__setattr__(self, "accrual_start", a_start)
        object.__setattr__(self, "accrual_end", a_end)
        if self.year_fraction is not None:
            yf = _exact_decimal(self.year_fraction, "year_fraction")
            if yf < Decimal("0"):
                raise ValueError(f"year_fraction must be >= 0 (got {yf})")
            object.__setattr__(self, "year_fraction", yf)
        if self.amount is not None:
            object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        if not isinstance(self.is_stub, bool):
            raise TypeError("is_stub must be a bool")
        if self.unresolved_trigger is not None and not isinstance(self.unresolved_trigger, PaymentTrigger):
            object.__setattr__(self, "unresolved_trigger", PaymentTrigger(str(self.unresolved_trigger)))
        if self.unresolved_reason is not None:
            object.__setattr__(self, "unresolved_reason", _text(self.unresolved_reason, "unresolved_reason"))
        if self.label is not None:
            object.__setattr__(self, "label", _text(self.label, "label"))

    @property
    def payment_date(self) -> date | None:
        return self.dates.adjusted_payment_date

    @property
    def is_resolved(self) -> bool:
        return self.dates.is_payment_date_resolved and self.unresolved_trigger is None


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowSchedule:
    """Immutable ordered sequence of :class:`ScheduledCashFlowEntry` records."""

    schedule_id: str
    entries: tuple[ScheduledCashFlowEntry, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        items = tuple(self.entries)
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, ScheduledCashFlowEntry):
                raise TypeError("entries must contain ScheduledCashFlowEntry instances")
            if item.entry_id in seen:
                raise ValueError(f"Duplicate entry_id {item.entry_id!r} in CashFlowSchedule")
            seen.add(item.entry_id)
        object.__setattr__(self, "entries", items)

    @property
    def resolved_entries(self) -> tuple[ScheduledCashFlowEntry, ...]:
        return tuple(e for e in self.entries if e.is_resolved)

    @property
    def unresolved_entries(self) -> tuple[ScheduledCashFlowEntry, ...]:
        return tuple(e for e in self.entries if not e.is_resolved)

    @property
    def is_fully_resolved(self) -> bool:
        return all(e.is_resolved for e in self.entries)

    def payment_dates(self) -> tuple[date | None, ...]:
        return tuple(e.payment_date for e in self.entries)
