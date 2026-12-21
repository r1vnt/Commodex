"""Physical quantity adjustment cashflows (short delivery, excess delivery, moisture/weight deductions)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "QuantityAdjustmentKind",
    "QuantityAdjustmentSpec",
    "build_quantity_adjustment",
)


class QuantityAdjustmentKind(StrEnum):
    """Commercial cause of a physical quantity monetary adjustment."""

    SHORT_DELIVERY = "short_delivery"
    EXCESS_DELIVERY = "excess_delivery"
    MOISTURE_DEDUCTION = "moisture_deduction"
    OUTTURN_VARIANCE = "outturn_variance"


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityAdjustmentSpec:
    """Monetary adjustment arising from measured/dry quantity differing from billed or contracted quantity."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    kind: QuantityAdjustmentKind
    reference_quantity: Decimal
    actual_quantity: Decimal
    adjustment_unit_price: Decimal
    moisture_deduction_fraction: Decimal = Decimal("0")
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        k = self.kind if isinstance(self.kind, QuantityAdjustmentKind) else QuantityAdjustmentKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        rq = _exact_decimal(self.reference_quantity, "reference_quantity")
        aq = _exact_decimal(self.actual_quantity, "actual_quantity")
        if rq < Decimal("0") or aq < Decimal("0"):
            raise ValueError("reference_quantity and actual_quantity must be >= 0")
        object.__setattr__(self, "reference_quantity", rq)
        object.__setattr__(self, "actual_quantity", aq)
        object.__setattr__(
            self, "adjustment_unit_price", _exact_decimal(self.adjustment_unit_price, "adjustment_unit_price")
        )
        m = _exact_decimal(self.moisture_deduction_fraction, "moisture_deduction_fraction")
        if m < Decimal("0") or m >= Decimal("1"):
            raise ValueError(f"moisture_deduction_fraction must lie in [0, 1) (got {m})")
        object.__setattr__(self, "moisture_deduction_fraction", m)


def build_quantity_adjustment(
    spec: QuantityAdjustmentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Calculate quantity adjustment cashflow (excess -> buyer pays seller; shortage/deduction -> seller credits buyer)."""
    if not isinstance(spec, QuantityAdjustmentSpec):
        raise TypeError(f"Expected QuantityAdjustmentSpec, got {type(spec).__name__}")

    if spec.kind is QuantityAdjustmentKind.MOISTURE_DEDUCTION:
        effective_actual = spec.actual_quantity * (Decimal("1") - spec.moisture_deduction_fraction)
        qty_delta = effective_actual - spec.reference_quantity
        cf_type = CashFlowType.MOISTURE_ADJUSTMENT
    else:
        qty_delta = spec.actual_quantity - spec.reference_quantity
        cf_type = CashFlowType.QUANTITY_ADJUSTMENT

    signed_buyer_to_seller = qty_delta * spec.adjustment_unit_price
    attrs = dict(spec.metadata.attributes)
    attrs["quantity_adjustment_kind"] = spec.kind.value
    attrs["quantity_delta"] = str(qty_delta)
    meta = replace(spec.metadata, attributes=attrs)

    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.buyer,
            receiver=spec.seller,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=signed_buyer_to_seller,
            cashflow_type=cf_type,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.buyer,
    )
