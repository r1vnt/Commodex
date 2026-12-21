"""Independent inspection, surveyor, and laboratory assay fee cashflows with optional party cost-splitting."""

from __future__ import annotations

from dataclasses import dataclass, field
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

__all__ = (
    "InspectionFeeSpec",
    "build_inspection_fee_cashflows",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InspectionFeeSpec:
    """Surveyor/assay/inspection fee supporting single-payer or buyer/seller split (e.g. 50/50)."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    inspector: PartyReference
    buyer: PartyReference
    seller: PartyReference | None = None
    payment_date: date | None
    total_fee: Decimal
    buyer_share: Decimal = Decimal("1")
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        fee = _exact_decimal(self.total_fee, "total_fee")
        if fee < Decimal("0"):
            raise ValueError(f"total_fee must be >= 0 (got {fee})")
        share = _exact_decimal(self.buyer_share, "buyer_share")
        if share < Decimal("0") or share > Decimal("1"):
            raise ValueError(f"buyer_share must lie in [0, 1] (got {share})")
        if share < Decimal("1") and self.seller is None:
            raise ValueError("seller is required when buyer_share < 1")
        object.__setattr__(self, "total_fee", fee)
        object.__setattr__(self, "buyer_share", share)


def build_inspection_fee_cashflows(
    spec: InspectionFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate one (single-payer) or two (buyer/seller split) inspection fee :class:`CashFlow` records."""
    if not isinstance(spec, InspectionFeeSpec):
        raise TypeError(f"Expected InspectionFeeSpec, got {type(spec).__name__}")
    buyer_amt = spec.total_fee * spec.buyer_share
    if spec.precision_policy is not None:
        buyer_amt = spec.precision_policy.apply(buyer_amt)
    seller_amt = spec.total_fee - buyer_amt

    flows: list[CashFlow] = []
    if buyer_amt > Decimal("0") or spec.seller is None:
        flows.append(
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-BUYER"),
                    instrument_id=spec.instrument_id,
                    currency=spec.currency,
                    payer=spec.buyer,
                    receiver=spec.inspector,
                    payment_date=spec.payment_date,
                    fixed_amount=buyer_amt,
                    cashflow_type=CashFlowType.INSPECTION_FEE,
                    economic_purpose=EconomicPurpose.SERVICE_CHARGE,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=spec.metadata,
                ),
                perspective_party=perspective_party if perspective_party is not None else spec.buyer,
            )
        )
    if spec.seller is not None and seller_amt > Decimal("0"):
        flows.append(
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-SELLER"),
                    instrument_id=spec.instrument_id,
                    currency=spec.currency,
                    payer=spec.seller,
                    receiver=spec.inspector,
                    payment_date=spec.payment_date,
                    fixed_amount=seller_amt,
                    cashflow_type=CashFlowType.INSPECTION_FEE,
                    economic_purpose=EconomicPurpose.SERVICE_CHARGE,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=spec.metadata,
                ),
                perspective_party=perspective_party if perspective_party is not None else spec.seller,
            )
        )
    return tuple(flows)
