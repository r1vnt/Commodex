"""Physical commodity consideration cashflows (crude oil, LNG cargoes, grain shipments, metals)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import Any

from ...payoffs.base import PayoffProtocol
from ...payoffs.context import PayoffContext
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..components import CashFlowComponent
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CommodityId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata, DateWindow
from ..money import _exact_decimal
from ..references import PartyReference
from ..resolution import build_payoff_context_from_inputs, resolve_payoff_result_to_cashflow

__all__ = (
    "CommodityPaymentSpec",
    "build_commodity_payment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityPaymentSpec:
    """Physical commodity purchase/sale consideration specification."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    payoff: PayoffProtocol | None = None
    commodity_id: CommodityId | str | None = None
    delivery_location_id: LocationId | str | None = None
    delivery_period: DateWindow | None = None
    determination_date: date | None = None
    cashflow_type: CashFlowType = CashFlowType.COMMODITY_PAYMENT
    components: Sequence[CashFlowComponent] = ()
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        has_fixed = self.quantity is not None and self.unit_price is not None
        if has_fixed == (self.payoff is not None):
            raise ValueError("CommodityPaymentSpec requires either (quantity and unit_price) OR payoff")
        if has_fixed:
            q = _exact_decimal(self.quantity, "quantity")
            if q < Decimal("0"):
                raise ValueError(f"quantity must be >= 0 (got {q})")
            object.__setattr__(self, "quantity", q)
            object.__setattr__(self, "unit_price", _exact_decimal(self.unit_price, "unit_price"))
        object.__setattr__(self, "components", tuple(self.components))


def build_commodity_payment(
    spec: CommodityPaymentSpec,
    *,
    payoff_context: PayoffContext | None = None,
    observations: Mapping[str, Any] | None = None,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Build a physical commodity consideration :class:`CashFlow`."""
    if not isinstance(spec, CommodityPaymentSpec):
        raise TypeError(f"Expected CommodityPaymentSpec, got {type(spec).__name__}")
    persp = perspective_party if perspective_party is not None else spec.buyer
    meta = replace(
        spec.metadata,
        commodity_id=CommodityId(str(spec.commodity_id)) if spec.commodity_id is not None else spec.metadata.commodity_id,
        delivery_location_id=(
            LocationId(str(spec.delivery_location_id))
            if spec.delivery_location_id is not None
            else spec.metadata.delivery_location_id
        ),
        delivery_period=spec.delivery_period or spec.metadata.delivery_period,
    )

    if spec.payoff is None:
        assert spec.quantity is not None and spec.unit_price is not None
        cf = build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=spec.cashflow_id,
                instrument_id=spec.instrument_id,
                currency=spec.currency,
                payer=spec.buyer,
                receiver=spec.seller,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                fixed_price=spec.unit_price,
                quantity=spec.quantity,
                cashflow_type=spec.cashflow_type,
                economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
            ),
            perspective_party=persp,
        )
    else:
        ctx = payoff_context if payoff_context is not None else build_payoff_context_from_inputs(observations=observations)
        res = spec.payoff.evaluate(ctx)
        cf = resolve_payoff_result_to_cashflow(
            res,
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            cashflow_type=spec.cashflow_type,
            currency=spec.currency,
            payment_date=spec.payment_date,
            nominal_payer=spec.buyer,
            nominal_receiver=spec.seller,
            perspective_party=persp,
            determination_date=spec.determination_date,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            economic_purpose=EconomicPurpose.PURCHASE_CONSIDERATION,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
            known_inputs=observations,
        )

    if spec.components:
        return cf.with_components(tuple(spec.components))
    return cf
