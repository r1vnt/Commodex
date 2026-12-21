"""Commodity purchase, offtake, and streaming prepayment cashflows and non-cash delivery offsets."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .interest import BalanceAdjustmentRecord, FinancingArrangementKind

__all__ = (
    "PrepaymentSpec",
    "build_prepayment_cashflow",
    "apply_prepayment_delivery_offset",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PrepaymentSpec:
    """Commodity purchase, pre-export, offtake, or streaming prepayment disbursement."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer_or_financier: PartyReference
    seller_or_producer: PartyReference
    payment_date: date | None
    prepayment_amount: Decimal
    arrangement_kind: FinancingArrangementKind = FinancingArrangementKind.COMMODITY_PREPAYMENT
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        amt = _exact_decimal(self.prepayment_amount, "prepayment_amount")
        if amt <= Decimal("0"):
            raise ValueError(f"prepayment_amount must be > 0 (got {amt})")
        object.__setattr__(self, "prepayment_amount", amt)
        ak = (
            self.arrangement_kind
            if isinstance(self.arrangement_kind, FinancingArrangementKind)
            else FinancingArrangementKind(str(self.arrangement_kind))
        )
        object.__setattr__(self, "arrangement_kind", ak)


def build_prepayment_cashflow(
    spec: PrepaymentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build initial prepayment disbursement :class:`CashFlow` (classified as ``FINANCING_PRINCIPAL``)."""
    if not isinstance(spec, PrepaymentSpec):
        raise TypeError(f"Expected PrepaymentSpec, got {type(spec).__name__}")
    meta = replace(
        spec.metadata,
        attributes={**dict(spec.metadata.attributes), "financing_arrangement": spec.arrangement_kind.value},
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.buyer_or_financier,
            receiver=spec.seller_or_producer,
            payment_date=spec.payment_date,
            fixed_amount=spec.prepayment_amount,
            cashflow_type=CashFlowType.PREPAYMENT,
            economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.buyer_or_financier,
    )


def apply_prepayment_delivery_offset(
    *,
    adjustment_id: str,
    instrument_id: InstrumentId | str,
    currency: CurrencyCode | str,
    effective_date: date,
    opening_prepayment_balance: Decimal,
    delivery_offset_amount: Decimal,
) -> BalanceAdjustmentRecord:
    """Record a non-cash reduction of an outstanding commodity prepayment via physical delivery offset."""
    opening = _exact_decimal(opening_prepayment_balance, "opening_prepayment_balance")
    offset = _exact_decimal(delivery_offset_amount, "delivery_offset_amount")
    if offset < Decimal("0") or offset > opening:
        raise ValueError(f"delivery_offset_amount ({offset}) must lie in [0, {opening}]")
    return BalanceAdjustmentRecord(
        adjustment_id=adjustment_id,
        instrument_id=InstrumentId(str(instrument_id)),
        currency=CurrencyCode(str(currency)),
        effective_date=effective_date,
        adjustment_kind="prepayment_delivery_offset",
        amount=-offset,
        opening_balance=opening,
        closing_balance=opening - offset,
        notes="Prepayment principal amortised by physical commodity delivery offset",
    )
