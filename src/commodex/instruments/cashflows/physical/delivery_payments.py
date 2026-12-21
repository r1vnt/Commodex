"""Physical delivery payment cashflows per cargo, shipment, pipeline batch, or warehouse lot."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..enums import CashFlowType
from ..identifiers import CashFlowId, CommodityId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata, DateWindow
from ..references import PartyReference
from .commodity_payments import CommodityPaymentSpec, build_commodity_payment

__all__ = (
    "DeliveryUnitKind",
    "DeliveryPaymentSpec",
    "build_delivery_payment",
)


class DeliveryUnitKind(StrEnum):
    """Physical delivery granularity associated with a delivery payment."""

    CARGO = "cargo"
    SHIPMENT = "shipment"
    PIPELINE_DELIVERY = "pipeline_delivery"
    LOT = "lot"
    PARCEL = "parcel"
    WARRANT = "warrant"


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryPaymentSpec:
    """Monetary payment linked to a distinct physical delivery obligation (cargo/shipment/lot)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    delivery_reference: str
    delivery_unit_kind: DeliveryUnitKind = DeliveryUnitKind.CARGO
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    delivered_quantity: Decimal | None = None
    unit_price: Decimal | None = None
    payoff: PayoffProtocol | None = None
    bill_of_lading_date: date | None = None
    delivery_period: DateWindow | None = None
    delivery_location_id: LocationId | str | None = None
    commodity_id: CommodityId | str | None = None
    physical_obligation_id: ObligationId | str | None = None
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "delivery_reference", _text(self.delivery_reference, "delivery_reference"))
        duk = (
            self.delivery_unit_kind
            if isinstance(self.delivery_unit_kind, DeliveryUnitKind)
            else DeliveryUnitKind(str(self.delivery_unit_kind))
        )
        object.__setattr__(self, "delivery_unit_kind", duk)


def build_delivery_payment(
    spec: DeliveryPaymentSpec,
    *,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Generate the monetary payment for a cargo/shipment/pipeline/lot delivery while keeping physical transfer separate."""
    if not isinstance(spec, DeliveryPaymentSpec):
        raise TypeError(f"Expected DeliveryPaymentSpec, got {type(spec).__name__}")
    attrs = dict(spec.metadata.attributes)
    attrs["delivery_reference"] = spec.delivery_reference
    attrs["delivery_unit_kind"] = spec.delivery_unit_kind.value
    if spec.bill_of_lading_date is not None:
        attrs["bill_of_lading_date"] = spec.bill_of_lading_date.isoformat()
    if spec.physical_obligation_id is not None:
        attrs["physical_obligation_id"] = str(spec.physical_obligation_id)
    meta = replace(spec.metadata, attributes=attrs)

    return build_commodity_payment(
        CommodityPaymentSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            buyer=spec.buyer,
            seller=spec.seller,
            payment_date=spec.payment_date,
            quantity=spec.delivered_quantity,
            unit_price=spec.unit_price,
            payoff=spec.payoff,
            commodity_id=spec.commodity_id,
            delivery_location_id=spec.delivery_location_id,
            delivery_period=spec.delivery_period,
            determination_date=spec.determination_date,
            cashflow_type=CashFlowType.DELIVERY_PAYMENT,
            leg_id=spec.leg_id,
            obligation_id=spec.physical_obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        payoff_context=payoff_context,
        observations=observations,
        perspective_party=perspective_party,
    )
