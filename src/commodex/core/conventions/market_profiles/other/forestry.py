"""Thin market convention profile template for forestry, timber, and pulp."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import Incoterm2020, LocationType
from ...payment.enums import PaymentLagUnit, PaymentTermType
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

__all__ = ["CAPABILITIES", "forestry_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.OPTIONAL,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.APPLICABLE,
)


def forestry_profile(
    profile_id: str = "TEMPLATE.OTHER.FORESTRY",
    *,
    commodity_id: str = "FORESTRY",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for forestry products."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.PHYSICAL,
        delivery_mechanism=PhysicalDeliveryMechanism.RAIL_DELIVERY,
        delivery_location_type=LocationType.TERMINAL,
        incoterm=Incoterm2020.FCA,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.DRY,
        quality_sector=CommodityQualitySector.FORESTRY,
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=30,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
