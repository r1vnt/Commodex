"""Thin market convention profile template for livestock."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
from ...payment.enums import PaymentLagUnit, PaymentTermType
from ...pricing.enums import PricingMethod
from ...quantity.measurement_basis import QuantityBasis
from ...quotation.enums import QuotationPreset
from ...settlement.enums import SettlementMethod
from ...settlement.physical import PhysicalDeliveryMechanism
from ..base import (
    CapabilitySupport,
    CommodityCapabilityProfile,
    MarketConventionProfile,
    MarketSector,
    compose_market_profile,
)

__all__ = ["CAPABILITIES", "livestock_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def livestock_profile(
    profile_id: str = "TEMPLATE.AGRICULTURE.LIVESTOCK",
    *,
    commodity_id: str = "LIVESTOCK",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for livestock."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.AGRICULTURE,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_LOT,
        settlement_method=SettlementMethod.CASH,
        delivery_mechanism=PhysicalDeliveryMechanism.TRUCK_DELIVERY,
        delivery_location_type=LocationType.FACILITY,
        quantity_unit="lb",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(("carcass_grade", "category"), ("average_weight", "lb")),
        pricing_method=PricingMethod.INDEX_LINKED_PRICE,
        pricing_currency="USD",
        pricing_unit="lb",
        payment_term=PaymentTermType.NET_N,
        payment_lag_days=2,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
