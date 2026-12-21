"""Delivery-point and geographic location differential adjustments."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference

__all__ = (
    "LocationAdjustmentSpec",
    "build_location_adjustment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class LocationAdjustmentSpec:
    """Monetary differential for delivering at an alternative location relative to the contractual reference location."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    quantity: Decimal
    differential_per_unit: Decimal
    reference_location_id: LocationId | str | None = None
    actual_location_id: LocationId | str | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        q = _exact_decimal(self.quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(
            self, "differential_per_unit", _exact_decimal(self.differential_per_unit, "differential_per_unit")
        )


def build_location_adjustment(
    spec: LocationAdjustmentSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute location differential cashflow ``Q * differential_per_unit`` (negative differential credits buyer)."""
    if not isinstance(spec, LocationAdjustmentSpec):
        raise TypeError(f"Expected LocationAdjustmentSpec, got {type(spec).__name__}")
    attrs = dict(spec.metadata.attributes)
    if spec.reference_location_id is not None:
        attrs["reference_location_id"] = str(spec.reference_location_id)
    if spec.actual_location_id is not None:
        attrs["actual_location_id"] = str(spec.actual_location_id)
    meta = replace(
        spec.metadata,
        delivery_location_id=(
            LocationId(str(spec.actual_location_id))
            if spec.actual_location_id is not None
            else spec.metadata.delivery_location_id
        ),
        attributes=attrs,
    )
    return build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.buyer,
            receiver=spec.seller,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_price=spec.differential_per_unit,
            quantity=spec.quantity,
            cashflow_type=CashFlowType.LOCATION_ADJUSTMENT,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.buyer,
    )
