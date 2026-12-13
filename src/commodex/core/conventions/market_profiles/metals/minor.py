"""Thin market convention profile template for minor metals."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import Incoterm2020, LocationType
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

__all__ = ["CAPABILITIES", "minor_metals_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def minor_metals_profile(
    profile_id: str = "TEMPLATE.METALS.MINOR",
    *,
    commodity_id: str = "MINOR_METALS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for minor metals."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.METALS,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/360",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.PHYSICAL,
        delivery_mechanism=PhysicalDeliveryMechanism.WAREHOUSE_WARRANT_TRANSFER,
        delivery_location_type=LocationType.WAREHOUSE,
        incoterm=Incoterm2020.FCA,
        quantity_unit="kg",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(("purity", "%"), ("impurities", "ppm")),
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="kg",
        payment_term=PaymentTermType.CASH_AGAINST_DOCUMENTS,
        payment_lag_days=10,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
