"""Thin market convention profile template for natural gas."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
from ...payment.enums import PaymentTermType
from ...pricing.enums import PricingMethod
from ...quality.enums import CommodityQualitySector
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

__all__ = ["CAPABILITIES", "natural_gas_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def natural_gas_profile(
    profile_id: str = "TEMPLATE.ENERGY.NATURAL_GAS",
    *,
    commodity_id: str = "NATURAL_GAS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for natural gas."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_MMBTU,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
        delivery_location_type=LocationType.HUB,
        quantity_unit="MMBtu",
        quantity_basis=QuantityBasis.ENERGY_EQUIVALENT,
        quality_sector=CommodityQualitySector.NATURAL_GAS,
        pricing_method=PricingMethod.AVERAGE_PRICE,
        pricing_currency="USD",
        pricing_unit="MMBtu",
        payment_term=PaymentTermType.END_OF_MONTH,
        overrides=overrides or None,
    )
