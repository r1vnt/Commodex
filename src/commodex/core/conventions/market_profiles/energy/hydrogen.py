"""Thin market convention profile template for hydrogen."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
from ...payment.enums import PaymentTermType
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

__all__ = ["CAPABILITIES", "hydrogen_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.APPLICABLE,
)


def hydrogen_profile(
    profile_id: str = "TEMPLATE.ENERGY.HYDROGEN",
    *,
    commodity_id: str = "HYDROGEN",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for hydrogen."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
        delivery_location_type=LocationType.PIPELINE_POINT,
        quantity_unit="kg",
        quantity_basis=QuantityBasis.STANDARD,
        quality_attributes=(
            ("purity", "%"),
            ("carbon_intensity", "kg_co2e/kg"),
        ),
        pricing_method=PricingMethod.FORMULA_PRICE,
        pricing_currency="USD",
        pricing_unit="kg",
        payment_term=PaymentTermType.END_OF_MONTH,
        overrides=overrides or None,
    )
