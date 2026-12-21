"""Receivables and commercial invoice discount charges backed by Core day-count conventions."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ....core.conventions import day_count as dc
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import InvoiceReference, PartyReference
from .interest import FinancingArrangementKind

__all__ = (
    "DiscountChargeSpec",
    "DiscountChargeResult",
    "build_discount_charge",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscountChargeSpec:
    """Receivables / invoice discounting charge ``D = Face * r_disc * alpha`` and net advance proceeds."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    seller_or_borrower: PartyReference
    factor_or_financier: PartyReference
    discount_date: date
    invoice_maturity_date: date
    invoice_face_value: Decimal
    annual_discount_rate: Decimal
    advance_rate_fraction: Decimal = Decimal("1")
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.RECEIVABLES_FINANCING
    invoice_reference: InvoiceReference | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if type(self.discount_date) is not date or type(self.invoice_maturity_date) is not date:
            raise TypeError("discount_date and invoice_maturity_date must be datetime.date instances")
        if self.invoice_maturity_date < self.discount_date:
            raise ValueError("invoice_maturity_date cannot precede discount_date")
        fv = _exact_decimal(self.invoice_face_value, "invoice_face_value")
        r = _exact_decimal(self.annual_discount_rate, "annual_discount_rate")
        ar = _exact_decimal(self.advance_rate_fraction, "advance_rate_fraction")
        if fv <= Decimal("0") or r < Decimal("0") or ar <= Decimal("0") or ar > Decimal("1"):
            raise ValueError("Invalid invoice_face_value, annual_discount_rate, or advance_rate_fraction")
        object.__setattr__(self, "invoice_face_value", fv)
        object.__setattr__(self, "annual_discount_rate", r)
        object.__setattr__(self, "advance_rate_fraction", ar)


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscountChargeResult:
    """Receivables discounting output separating financing discount charge from net principal advance."""

    year_fraction: Decimal
    gross_advance_base: Decimal
    discount_amount: Decimal
    net_advance_proceeds: Decimal
    discount_charge_cashflow: CashFlow
    net_advance_cashflow: CashFlow


def build_discount_charge(
    spec: DiscountChargeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> DiscountChargeResult:
    """Compute invoice discount charge via Core ``year_fraction`` alongside net advance proceeds."""
    if not isinstance(spec, DiscountChargeSpec):
        raise TypeError(f"Expected DiscountChargeSpec, got {type(spec).__name__}")
    alpha = dc.year_fraction(spec.discount_date, spec.invoice_maturity_date, spec.day_count_convention)
    gross_base = spec.invoice_face_value * spec.advance_rate_fraction
    discount = gross_base * spec.annual_discount_rate * alpha
    if spec.precision_policy is not None:
        discount = spec.precision_policy.apply(discount)
    net_proceeds = gross_base - discount

    meta = replace(
        spec.metadata,
        invoice_reference=spec.invoice_reference or spec.metadata.invoice_reference,
        attributes={
            **dict(spec.metadata.attributes),
            "financing_arrangement": spec.arrangement_kind.value,
            "day_count_convention": str(spec.day_count_convention),
        },
    )
    persp = perspective_party if perspective_party is not None else spec.seller_or_borrower

    disc_cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-DISC"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.seller_or_borrower,
            receiver=spec.factor_or_financier,
            payment_date=spec.discount_date,
            accrual_start=spec.discount_date,
            accrual_end=spec.invoice_maturity_date,
            fixed_amount=discount,
            cashflow_type=CashFlowType.DISCOUNT_CHARGE,
            economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
    adv_cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-NETADV"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.factor_or_financier,
            receiver=spec.seller_or_borrower,
            payment_date=spec.discount_date,
            fixed_amount=net_proceeds,
            cashflow_type=CashFlowType.ADVANCE,
            economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
    return DiscountChargeResult(
        year_fraction=alpha,
        gross_advance_base=gross_base,
        discount_amount=discount,
        net_advance_proceeds=net_proceeds,
        discount_charge_cashflow=disc_cf,
        net_advance_cashflow=adv_cf,
    )
