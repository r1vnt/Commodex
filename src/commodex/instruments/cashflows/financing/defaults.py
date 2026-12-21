"""Contractually specified financing default-interest, late-payment, breakage, and enforcement payments."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.conventions import day_count as dc
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "DefaultPaymentKind",
    "DefaultPaymentSpec",
    "build_default_payment_cashflow",
)


class DefaultPaymentKind(StrEnum):
    """Contractually specified default-related payment category."""

    DEFAULT_INTEREST = "default_interest"
    LATE_PAYMENT_FEE = "late_payment_fee"
    BREAKAGE_COST = "breakage_cost"
    ENFORCEMENT_EXPENSE = "enforcement_expense"


@dataclass(frozen=True, slots=True, kw_only=True)
class DefaultPaymentSpec:
    """Default interest surcharge or contractual late-payment/breakage/enforcement payment."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    defaulting_party: PartyReference
    non_defaulting_party: PartyReference
    payment_date: date | None
    kind: DefaultPaymentKind
    overdue_amount: Decimal | None = None
    default_annual_rate: Decimal | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    fixed_charge_amount: Decimal | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, DefaultPaymentKind) else DefaultPaymentKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        if k is DefaultPaymentKind.DEFAULT_INTEREST:
            if (
                self.overdue_amount is None
                or self.default_annual_rate is None
                or self.accrual_start is None
                or self.accrual_end is None
            ):
                raise ValueError(
                    "DEFAULT_INTEREST requires overdue_amount, default_annual_rate, accrual_start, and accrual_end"
                )
            oa = _exact_decimal(self.overdue_amount, "overdue_amount")
            dr = _exact_decimal(self.default_annual_rate, "default_annual_rate")
            if oa < Decimal("0") or dr < Decimal("0"):
                raise ValueError("overdue_amount and default_annual_rate must be >= 0")
            object.__setattr__(self, "overdue_amount", oa)
            object.__setattr__(self, "default_annual_rate", dr)
        else:
            if self.fixed_charge_amount is None:
                raise ValueError(f"{k.value} requires fixed_charge_amount")
            fc = _exact_decimal(self.fixed_charge_amount, "fixed_charge_amount")
            if fc < Decimal("0"):
                raise ValueError("fixed_charge_amount must be >= 0")
            object.__setattr__(self, "fixed_charge_amount", fc)


def build_default_payment_cashflow(
    spec: DefaultPaymentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute contractual default-interest (via Core ``year_fraction``) or fixed default/breakage fee."""
    if not isinstance(spec, DefaultPaymentSpec):
        raise TypeError(f"Expected DefaultPaymentSpec, got {type(spec).__name__}")

    if spec.kind is DefaultPaymentKind.DEFAULT_INTEREST:
        assert (
            spec.overdue_amount is not None
            and spec.default_annual_rate is not None
            and spec.accrual_start is not None
            and spec.accrual_end is not None
        )
        alpha = dc.year_fraction(spec.accrual_start, spec.accrual_end, spec.day_count_convention)
        amount = spec.overdue_amount * spec.default_annual_rate * alpha
        cf_type = CashFlowType.LATE_PAYMENT
        ep = EconomicPurpose.FINANCING_EXPENSE_OR_INCOME
    else:
        assert spec.fixed_charge_amount is not None
        amount = spec.fixed_charge_amount
        cf_type = CashFlowType.LATE_PAYMENT if spec.kind is DefaultPaymentKind.LATE_PAYMENT_FEE else CashFlowType.PENALTY
        ep = EconomicPurpose.COMPENSATION

    meta = replace(
        spec.metadata,
        attributes={**dict(spec.metadata.attributes), "default_payment_kind": spec.kind.value},
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.defaulting_party,
            receiver=spec.non_defaulting_party,
            payment_date=spec.payment_date,
            accrual_start=spec.accrual_start,
            accrual_end=spec.accrual_end,
            fixed_amount=amount,
            cashflow_type=cf_type,
            economic_purpose=ep,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.defaulting_party,
    )
