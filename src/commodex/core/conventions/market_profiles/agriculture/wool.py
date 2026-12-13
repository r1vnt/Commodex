"""Thin market convention profile template for wool."""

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

__all__ = ["CAPABILITIES", "wool_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.SUPPORTED,
)


def wool_profile(
    profile_id: str = "TEMPLATE.AGRICULTURE.WOOL",
    *,
    commodity_id: str = "WOOL",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for wool."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.AGRICULTURE,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.PHYSICAL,
        delivery_mechanism=PhysicalDeliveryMechanism.WAREHOUSE_RECEIPT,
        delivery_location_type=LocationType.WAREHOUSE,
        incoterm=Incoterm2020.FOB,
        quantity_unit="kg",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(
            ("fibre_diameter", "micron"),
            ("staple_length", "mm"),
            ("clean_yield", "%"),
        ),
        pricing_method=PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL,
        pricing_currency="USD",
        pricing_unit="kg",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=14,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
