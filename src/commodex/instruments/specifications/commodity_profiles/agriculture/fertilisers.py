"""Fertilisers (urea, DAP, MAP, potash, ammonia) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

FERTILISERS_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.FERTILISERS",
    commodity_family="fertilisers",
    sector=CommoditySector.FERTILISERS,
    description="Schema for nitrogen, phosphate, and potash fertiliser specifications.",
    physical_attributes=(
        ("grade", "Fertiliser chemical grade (e.g. granular urea 46% N, DAP 18-46-0, MOP 60% K2O)", "quality", ("grade_id", "nutrient_concentration")),
        ("moisture", "Maximum moisture and prill/granule sizing specification", "quality", ("moisture_pct",)),
        ("location", "Delivery port, barge terminal, or warehouse", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference fertiliser FOB/CFR weekly assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne",),
    typical_quotation_units=("USD/tonne",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("granulometry", "biuret_limit", "bulk_vs_bagged", "incoterm"),
)

__all__ = ["FERTILISERS_PROFILE"]
