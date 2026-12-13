"""Thin market convention profile template for seafood commodities."""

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

__all__ = ["CAPABILITIES", "seafood_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.OPTIONAL,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.APPLICABLE,
)


def seafood_profile(
    profile_id: str = "TEMPLATE.OTHER.SEAFOOD",
    *,
    commodity_id: str = "SEAFOOD",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for seafood."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.HYBRID,
        delivery_mechanism=PhysicalDeliveryMechanism.TRUCK_DELIVERY,
        delivery_location_type=LocationType.TERMINAL,
        incoterm=Incoterm2020.DAP,
        quantity_unit="kg",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(
            ("species", "category"),
            ("weight_class", "kg"),
            ("freshness_grade", "category"),
        ),
        pricing_method=PricingMethod.INDEX_LINKED_PRICE,
        pricing_currency="USD",
        pricing_unit="kg",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=14,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
