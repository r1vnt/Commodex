"""Canonical payment term definitions for all 13 contractual payment conventions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from .enums import PaymentAnchorType, PaymentLagUnit, PaymentTermType
from .payment_lags import (
    PaymentLagRule,
    business_days_lag,
    calendar_days_lag,
    following_month_day_lag,
)

__all__ = [
    "PaymentTermsRule",
    "default_payment_terms",
]


@dataclass(frozen=True, slots=True)
class PaymentTermsRule:
    """Named payment term pairing term classification, anchor event, and lag rule."""

    term_type: PaymentTermType | str
    anchor: PaymentAnchorType | str
    lag_rule: PaymentLagRule
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "term_type", PaymentTermType(self.term_type))
        object.__setattr__(self, "anchor", PaymentAnchorType(self.anchor))
        if not isinstance(self.lag_rule, PaymentLagRule):
            raise TypeError("lag_rule must be a PaymentLagRule")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def default_payment_terms(
    term_type: PaymentTermType | str,
    *,
    lag_days: int | None = None,
    lag_unit: PaymentLagUnit | str | None = None,
    day_of_following_month: int = 20,
    calendar_id: str | None = None,
) -> PaymentTermsRule:
    """Build a canonical :class:`PaymentTermsRule` for any of the 13 payment term conventions."""
    tt = PaymentTermType(term_type)

    if tt is PaymentTermType.ADVANCE_PAYMENT:
        days = -2 if lag_days is None else lag_days
        unit = PaymentLagUnit.BUSINESS_DAYS if lag_unit is None else PaymentLagUnit(lag_unit)
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.DELIVERY_DATE,
            lag_rule=PaymentLagRule(unit=unit, days=days, calendar_id=calendar_id),
            description="Payment required before delivery",
        )

    if tt is PaymentTermType.CASH_ON_DELIVERY:
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.DELIVERY_DATE,
            lag_rule=PaymentLagRule(unit=PaymentLagUnit.SAME_DAY, days=0, calendar_id=calendar_id),
            description="Payment linked to delivery",
        )

    if tt is PaymentTermType.CASH_AGAINST_DOCUMENTS:
        days = 0 if lag_days is None else lag_days
        lag = (
            PaymentLagRule(unit=PaymentLagUnit.SAME_DAY, days=0, calendar_id=calendar_id)
            if days == 0 and lag_unit is None
            else business_days_lag(days, calendar_id=calendar_id)
        )
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.DOCUMENT_PRESENTATION_DATE,
            lag_rule=lag,
            description="Payment against presentation of required documents",
        )

    if tt is PaymentTermType.NET_N:
        days = 30 if lag_days is None else lag_days
        unit = PaymentLagUnit.CALENDAR_DAYS if lag_unit is None else PaymentLagUnit(lag_unit)
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.INVOICE_DATE,
            lag_rule=PaymentLagRule(unit=unit, days=days, calendar_id=calendar_id),
            description=f"Net {days} {unit.value}",
        )

    if tt is PaymentTermType.END_OF_MONTH:
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.END_OF_DELIVERY_MONTH,
            lag_rule=following_month_day_lag(
                day_of_following_month,
                month_offset=1,
                business_day=(lag_unit == PaymentLagUnit.BUSINESS_DAY_OF_FOLLOWING_MONTH),
                calendar_id=calendar_id,
            ),
            description="Payment relative to end of delivery month",
        )

    if tt is PaymentTermType.INVOICE_DATE:
        days = 5 if lag_days is None else lag_days
        unit = PaymentLagUnit.BUSINESS_DAYS if lag_unit is None else PaymentLagUnit(lag_unit)
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.INVOICE_DATE,
            lag_rule=PaymentLagRule(unit=unit, days=days, calendar_id=calendar_id),
            description="Payment relative to commercial invoice issuance",
        )

    if tt is PaymentTermType.BILL_OF_LADING:
        days = 30 if lag_days is None else lag_days
        unit = PaymentLagUnit.CALENDAR_DAYS if lag_unit is None else PaymentLagUnit(lag_unit)
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.BILL_OF_LADING_DATE,
            lag_rule=PaymentLagRule(unit=unit, days=days, calendar_id=calendar_id),
            description="Payment relative to shipment bill-of-lading date",
        )

    if tt is PaymentTermType.PROVISIONAL_PAYMENT:
        days = 5 if lag_days is None else lag_days
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.INVOICE_DATE,
            lag_rule=business_days_lag(days, calendar_id=calendar_id),
            description="Initial provisional payment subject to later true-up",
        )

    if tt is PaymentTermType.INSTALMENT_PAYMENT:
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.EXPLICIT_DATE,
            lag_rule=PaymentLagRule(unit=PaymentLagUnit.SAME_DAY, days=0, calendar_id=calendar_id),
            description="Multiple scheduled milestone payments",
        )

    if tt is PaymentTermType.DEFERRED_PAYMENT:
        days = 60 if lag_days is None else lag_days
        unit = PaymentLagUnit.CALENDAR_DAYS if lag_unit is None else PaymentLagUnit(lag_unit)
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.DELIVERY_DATE,
            lag_rule=PaymentLagRule(unit=unit, days=days, calendar_id=calendar_id),
            description="Contractually agreed deferred payment",
        )

    if tt is PaymentTermType.OPEN_ACCOUNT:
        days = 30 if lag_days is None else lag_days
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.INVOICE_DATE,
            lag_rule=calendar_days_lag(days, calendar_id=calendar_id),
            description="Bilateral open-account payment arrangement",
        )

    if tt is PaymentTermType.LETTER_OF_CREDIT:
        days = 0 if lag_days is None else lag_days
        lag = (
            PaymentLagRule(unit=PaymentLagUnit.SAME_DAY, days=0, calendar_id=calendar_id)
            if days == 0 and lag_unit is None
            else calendar_days_lag(days, calendar_id=calendar_id)
        )
        return PaymentTermsRule(
            term_type=tt,
            anchor=PaymentAnchorType.DOCUMENT_PRESENTATION_DATE,
            lag_rule=lag,
            description="Documentary letter-of-credit payment convention",
        )

    # PaymentTermType.DOCUMENTARY_COLLECTION
    days = 0 if lag_days is None else lag_days
    lag = (
        PaymentLagRule(unit=PaymentLagUnit.SAME_DAY, days=0, calendar_id=calendar_id)
        if days == 0 and lag_unit is None
        else calendar_days_lag(days, calendar_id=calendar_id)
    )
    return PaymentTermsRule(
        term_type=tt,
        anchor=PaymentAnchorType.DOCUMENT_PRESENTATION_DATE,
        lag_rule=lag,
        description="Document-linked settlement collection arrangement",
    )
