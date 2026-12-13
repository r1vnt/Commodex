"""Thin market convention profile template for ferrous and non-ferrous metal scrap."""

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

__all__ = ["CAPABILITIES", "scrap_metals_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.OPTIONAL,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def scrap_metals_profile(
    profile_id: str = "TEMPLATE.METALS.SCRAP",
    *,
    commodity_id: str = "SCRAP_METALS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for scrap metals."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.METALS,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/360",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_LOADING,
        delivery_location_type=LocationType.PORT,
        incoterm=Incoterm2020.CFR,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(("scrap_grade", "category"), ("residual_copper", "%")),
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.LETTER_OF_CREDIT,
        payment_lag_days=15,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
