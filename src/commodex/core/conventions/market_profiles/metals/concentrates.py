"""Thin market convention profile template for metal concentrates (provisional/assay pricing)."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import Incoterm2020, LocationType
from ...payment.enums import PaymentLagUnit, PaymentTermType
from ...pricing.enums import PricingMethod
from ...quality.enums import CommodityQualitySector
from ...quantity.measurement_basis import QuantityBasis
from ...quotation.enums import QuotationPreset
from ...settlement.enums import SettlementEvent, SettlementMethod
from ...settlement.physical import PhysicalDeliveryMechanism
from ..base import (
    CapabilitySupport,
    CommodityCapabilityProfile,
    MarketConventionProfile,
    MarketSector,
    compose_market_profile,
)

__all__ = ["CAPABILITIES", "concentrates_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def concentrates_profile(
    profile_id: str = "TEMPLATE.METALS.CONCENTRATES",
    *,
    commodity_id: str = "CONCENTRATES",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for metal concentrates."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.METALS,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/360",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        settlement_event=SettlementEvent.PROVISIONAL_SETTLEMENT,
        allow_provisional_settlement=True,
        delivery_mechanism=PhysicalDeliveryMechanism.VESSEL_DISCHARGE,
        delivery_location_type=LocationType.PORT,
        incoterm=Incoterm2020.CIF,
        quantity_unit="tonne",
        quantity_basis=QuantityBasis.DRY,
        quality_sector=CommodityQualitySector.COPPER_CONCENTRATES,
        pricing_method=PricingMethod.PROVISIONAL_PRICE,
        pricing_currency="USD",
        pricing_unit="tonne",
        payment_term=PaymentTermType.PROVISIONAL_PAYMENT,
        payment_lag_days=10,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
