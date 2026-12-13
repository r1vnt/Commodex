"""Core payment convention types and Calendar settlement-calendar delegation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.settlement_calendars import (
    SettlementAnchor,
    SettlementAnchorKind,
    SettlementEventType,
    SettlementLagRule,
    SettlementPaymentEvent,
    resolve_payment_date,
)
from ...calendar.types import UTCTimestamp
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .deferred_payment import DeferredPaymentRule
from .documentary import (
    CashAgainstDocumentsRule,
    DocumentaryCollectionConvention,
    LetterOfCreditConvention,
)
from .enums import PaymentAnchorType, PaymentTermType
from .instalments import InstalmentScheduleConvention
from .invoicing import InvoicingConvention
from .late_payment import LatePaymentRule
from .payment_basis import PaymentBasisRule
from .payment_lags import PaymentLagRule
from .payment_terms import PaymentTermsRule
from .prepayment import PrepaymentRule

__all__ = [
    "PaymentContext",
    "PaymentConvention",
    "PaymentReference",
    "to_calendar_anchor_kind",
]

_ANCHOR_TO_CALENDAR: dict[PaymentAnchorType, SettlementAnchorKind] = {
    PaymentAnchorType.TRADE_DATE: SettlementAnchorKind.TRADE_DATE,
    PaymentAnchorType.DELIVERY_DATE: SettlementAnchorKind.LAST_ELIGIBLE_DELIVERY_DAY,
    PaymentAnchorType.END_OF_DELIVERY_MONTH: SettlementAnchorKind.END_OF_DELIVERY_MONTH,
    PaymentAnchorType.END_OF_DELIVERY_PERIOD: SettlementAnchorKind.END_OF_DELIVERY_PERIOD,
    PaymentAnchorType.INVOICE_DATE: SettlementAnchorKind.INVOICE_DATE,
    PaymentAnchorType.BILL_OF_LADING_DATE: SettlementAnchorKind.EXPLICIT_DATE,
    PaymentAnchorType.DOCUMENT_PRESENTATION_DATE: SettlementAnchorKind.EXPLICIT_DATE,
    PaymentAnchorType.NOTICE_DATE: SettlementAnchorKind.NOTICE_DATE,
    PaymentAnchorType.FINAL_FIXING_DATE: SettlementAnchorKind.FINAL_FIXING,
    PaymentAnchorType.EXPIRY_DATE: SettlementAnchorKind.EXPIRY,
    PaymentAnchorType.EXPLICIT_DATE: SettlementAnchorKind.EXPLICIT_DATE,
}


def to_calendar_anchor_kind(anchor: PaymentAnchorType | str) -> SettlementAnchorKind:
    """Map a :class:`PaymentAnchorType` to :class:`SettlementAnchorKind` for Calendar."""
    return _ANCHOR_TO_CALENDAR[PaymentAnchorType(anchor)]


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


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class PaymentReference:
    """Explicit identifier and optional version for a payment convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class PaymentContext:
    """Contextual inputs for resolving payment dates and terms."""

    contract_id: str | None = None
    anchor_date: date | None = None
    currency: str | None = None
    calendar_id: str | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in ("contract_id", "currency", "calendar_id"):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
        if self.anchor_date is not None:
            _exact_date(self.anchor_date, "anchor_date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class PaymentConvention:
    """Declarative payment convention supplying anchors and lags to Calendar."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    payment_terms: PaymentTermsRule
    payment_basis: PaymentBasisRule = PaymentBasisRule()
    payment_calendar_id: str | None = None
    instalments: InstalmentScheduleConvention | None = None
    prepayment: PrepaymentRule | None = None
    deferred_payment: DeferredPaymentRule | None = None
    late_payment: LatePaymentRule | None = None
    invoicing: InvoicingConvention | None = None
    letter_of_credit: LetterOfCreditConvention | None = None
    documentary_collection: DocumentaryCollectionConvention | None = None
    cash_against_documents: CashAgainstDocumentsRule | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        if not isinstance(self.payment_terms, PaymentTermsRule):
            raise TypeError("payment_terms must be a PaymentTermsRule")
        if not isinstance(self.payment_basis, PaymentBasisRule):
            raise TypeError("payment_basis must be a PaymentBasisRule")
        cal_id = _opt_text(self.payment_calendar_id, "payment_calendar_id")
        if cal_id is None:
            cal_id = self.payment_terms.lag_rule.calendar_id
        object.__setattr__(self, "payment_calendar_id", cal_id)

        optional_checks = (
            ("instalments", InstalmentScheduleConvention),
            ("prepayment", PrepaymentRule),
            ("deferred_payment", DeferredPaymentRule),
            ("late_payment", LatePaymentRule),
            ("invoicing", InvoicingConvention),
            ("letter_of_credit", LetterOfCreditConvention),
            ("documentary_collection", DocumentaryCollectionConvention),
            ("cash_against_documents", CashAgainstDocumentsRule),
        )
        for attr, expected_cls in optional_checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected_cls):
                raise TypeError(f"{attr} must be a {expected_cls.__name__}")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> PaymentReference:
        return PaymentReference(self.convention_id, self.version)

    @property
    def term_type(self) -> PaymentTermType:
        return cast(PaymentTermType, self.payment_terms.term_type)

    @property
    def lag_rule(self) -> PaymentLagRule:
        return self.payment_terms.lag_rule

    def to_calendar_lag_rule(self) -> SettlementLagRule:
        """Project this convention's lag rule for ``calendar/settlement_calendars.py``."""
        return self.payment_terms.lag_rule.to_calendar_lag_rule(rule_id=str(self.convention_id))

    def to_settlement_anchor(
        self,
        anchor_date: date,
        *,
        publication_date: date | None = None,
        reference_id: str | None = None,
    ) -> SettlementAnchor:
        """Construct a Calendar :class:`SettlementAnchor` for this convention's anchor type."""
        return SettlementAnchor(
            kind=to_calendar_anchor_kind(self.payment_terms.anchor),
            scheduled_date=_exact_date(anchor_date, "anchor_date"),
            publication_date=_exact_date(publication_date, "publication_date")
            if publication_date is not None
            else None,
            reference_id=reference_id,
            metadata={"payment_anchor": cast(PaymentAnchorType, self.payment_terms.anchor).value},
        )

    def resolve_payment_event(
        self,
        anchor_date: date,
        payment_calendar: Any,
        *,
        event_type: SettlementEventType = SettlementEventType.PHYSICAL_INVOICE_DUE,
        publication_date: date | None = None,
        reference_id: str | None = None,
    ) -> SettlementPaymentEvent:
        """Delegate actual payment-date calculation to ``calendar/settlement_calendars.py``."""
        anchor = self.to_settlement_anchor(
            anchor_date,
            publication_date=publication_date,
            reference_id=reference_id,
        )
        return resolve_payment_date(
            anchor,
            lag_rule=self.to_calendar_lag_rule(),
            payment_calendar=payment_calendar,
            event_type=event_type,
        )
