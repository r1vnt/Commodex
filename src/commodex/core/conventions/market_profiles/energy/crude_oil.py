"""Thin market convention profile template for crude oil."""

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

__all__ = ["CAPABILITIES", "crude_oil_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def crude_oil_profile(
    profile_id: str = "TEMPLATE.ENERGY.CRUDE_OIL",
    *,
    commodity_id: str = "CRUDE_OIL",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for crude oil."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_BBL,
        settlement_method=SettlementMethod.HYBRID,
        allow_provisional_settlement=True,
        delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_LOADING,
        delivery_location_type=LocationType.PORT,
        incoterm=Incoterm2020.FOB,
        quantity_unit="bbl",
        quantity_basis=QuantityBasis.NET,
        quality_sector=CommodityQualitySector.CRUDE_OIL,
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="bbl",
        payment_term=PaymentTermType.BILL_OF_LADING,
        payment_lag_days=30,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
