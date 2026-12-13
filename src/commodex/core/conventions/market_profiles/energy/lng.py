"""Thin market convention profile template for liquefied natural gas (LNG)."""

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

__all__ = ["CAPABILITIES", "lng_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.SUPPORTED,
    flow_count=CapabilitySupport.SUPPORTED,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def lng_profile(
    profile_id: str = "TEMPLATE.ENERGY.LNG",
    *,
    commodity_id: str = "LNG",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for LNG cargoes."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="FLOW_DAYS",
        quotation_preset=QuotationPreset.USD_PER_MMBTU,
        settlement_method=SettlementMethod.HYBRID,
        allow_provisional_settlement=True,
        delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_DISCHARGE,
        delivery_location_type=LocationType.TERMINAL,
        incoterm=Incoterm2020.DAP,
        quantity_unit="MMBtu",
        quantity_basis=QuantityBasis.ENERGY_EQUIVALENT,
        quality_sector=CommodityQualitySector.LNG,
        pricing_method=PricingMethod.FORMULA_PRICE,
        pricing_currency="USD",
        pricing_unit="MMBtu",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=10,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
