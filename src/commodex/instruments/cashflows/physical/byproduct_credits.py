"""By-product metal/hydrocarbon credits and commercial volume rebates."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CommodityId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "CreditOrRebateKind",
    "ByproductCreditSpec",
    "build_byproduct_credit_cashflow",
)


class CreditOrRebateKind(StrEnum):
    """Category of physical commodity recovery, credit, or commercial rebate."""

    BYPRODUCT_CREDIT = "byproduct_credit"
    COMMERCIAL_REBATE = "commercial_rebate"
    VOLUME_DISCOUNT = "volume_discount"


@dataclass(frozen=True, slots=True, kw_only=True)
class ByproductCreditSpec:
    """Payable by-product credit (e.g. gold/silver in concentrate) or commercial volume rebate."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    credit_payer: PartyReference
    credit_receiver: PartyReference
    payment_date: date | None
    kind: CreditOrRebateKind = CreditOrRebateKind.BYPRODUCT_CREDIT
    payable_quantity: Decimal
    unit_credit_price: Decimal
    refining_deduction_per_unit: Decimal = Decimal("0")
    byproduct_commodity_id: CommodityId | str | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, CreditOrRebateKind) else CreditOrRebateKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        for attr in ("payable_quantity", "unit_credit_price", "refining_deduction_per_unit"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


def build_byproduct_credit_cashflow(
    spec: ByproductCreditSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute net payable by-product credit or commercial rebate cashflow."""
    if not isinstance(spec, ByproductCreditSpec):
        raise TypeError(f"Expected ByproductCreditSpec, got {type(spec).__name__}")
    net_unit_price = max(spec.unit_credit_price - spec.refining_deduction_per_unit, Decimal("0"))
    amount = spec.payable_quantity * net_unit_price

    if spec.kind is CreditOrRebateKind.BYPRODUCT_CREDIT:
        cf_type = CashFlowType.BYPRODUCT_CREDIT
        ep = EconomicPurpose.PURCHASE_CONSIDERATION
    elif spec.kind is CreditOrRebateKind.COMMERCIAL_REBATE:
        cf_type = CashFlowType.REBATE
        ep = EconomicPurpose.REFUND_OR_CORRECTION
    else:
        cf_type = CashFlowType.DISCOUNT
        ep = EconomicPurpose.REFUND_OR_CORRECTION

    meta = replace(
        spec.metadata,
        commodity_id=(
            CommodityId(str(spec.byproduct_commodity_id))
            if spec.byproduct_commodity_id is not None
            else spec.metadata.commodity_id
        ),
        attributes={**dict(spec.metadata.attributes), "credit_kind": spec.kind.value},
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.credit_payer,
            receiver=spec.credit_receiver,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=amount,
            cashflow_type=cf_type,
            economic_purpose=ep,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.credit_receiver,
    )
