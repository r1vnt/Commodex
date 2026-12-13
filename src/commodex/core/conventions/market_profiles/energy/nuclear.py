"""Thin market convention profile template for nuclear fuels (uranium / UF6)."""

from __future__ import annotations

from typing import Any

from ...delivery.enums import LocationType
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

__all__ = ["CAPABILITIES", "nuclear_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.APPLICABLE,
)


def nuclear_profile(
    profile_id: str = "TEMPLATE.ENERGY.NUCLEAR",
    *,
    commodity_id: str = "NUCLEAR_FUELS",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for nuclear fuels."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.ENERGY,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/360",
        quotation_preset=QuotationPreset.USD_PER_TONNE,
        settlement_method=SettlementMethod.PHYSICAL,
        delivery_mechanism=PhysicalDeliveryMechanism.BOOK_TRANSFER,
        delivery_location_type=LocationType.FACILITY,
        quantity_unit="lb",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(("u3o8_purity", "%"), ("moisture", "%")),
        pricing_method=PricingMethod.INDEX_LINKED_PRICE,
        pricing_currency="USD",
        pricing_unit="lb",
        payment_term=PaymentTermType.INVOICE_DATE,
        payment_lag_days=30,
        payment_lag_unit=PaymentLagUnit.CALENDAR_DAYS,
        overrides=overrides or None,
    )
