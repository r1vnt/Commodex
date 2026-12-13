"""Thin market convention profile template for gemstones and diamonds."""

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

__all__ = ["CAPABILITIES", "gemstones_profile"]

CAPABILITIES = CommodityCapabilityProfile(
    physical=CapabilitySupport.SUPPORTED,
    cash=CapabilitySupport.APPLICABLE,
    flow_count=CapabilitySupport.NOT_APPLICABLE,
    quality=CapabilitySupport.SUPPORTED,
    benchmark_pricing=CapabilitySupport.APPLICABLE,
)


def gemstones_profile(
    profile_id: str = "TEMPLATE.OTHER.GEMSTONES",
    *,
    commodity_id: str = "GEMSTONES",
    **overrides: Any,
) -> MarketConventionProfile:
    """Build a thin compositional convention profile template for gemstones."""
    return compose_market_profile(
        profile_id=profile_id,
        commodity_id=commodity_id,
        sector=MarketSector.OTHER,
        capabilities=CAPABILITIES,
        day_count_convention="ACT/365F",
        quotation_preset=QuotationPreset.USD_PER_LOT,
        settlement_method=SettlementMethod.PHYSICAL,
        delivery_mechanism=PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
        delivery_location_type=LocationType.VAULT,
        quantity_unit="carat",
        quantity_basis=QuantityBasis.NET,
        quality_attributes=(
            ("carat_weight", "carat"),
            ("colour_grade", "category"),
            ("clarity_grade", "category"),
            ("certification", "category"),
        ),
        pricing_method=PricingMethod.FIXED_PRICE,
        pricing_currency="USD",
        pricing_unit="carat",
        payment_term=PaymentTermType.CASH_AGAINST_DOCUMENTS,
        payment_lag_days=2,
        payment_lag_unit=PaymentLagUnit.BUSINESS_DAYS,
        overrides=overrides or None,
    )
