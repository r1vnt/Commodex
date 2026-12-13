"""Livestock (live cattle, feeder cattle, lean hogs) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

LIVESTOCK_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.LIVESTOCK",
    commodity_family="livestock",
    sector=CommoditySector.LIVESTOCK,
    description="Schema for live and carcass livestock specifications.",
    common_attributes=(
        ("delivery_or_index_reference", "Approved delivery point or cash-settled livestock index reference", "delivery", ("delivery_location", "location_id", "benchmark_id", "index_id")),
    ),
    physical_attributes=(
        ("weight_basis", "Live-weight or carcass-weight basis and head weight bounds", "quantity", ("measurement_basis", "weight_range")),
        ("grade", "Yield and quality grading standard", "quality", ("grade_id",)),
    ),
    typical_quantity_units=("lb", "kg", "tonne"),
    typical_quotation_units=("USc/lb", "USD/kg"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("sex_class", "dressing_percentage", "health_certificate"),
)

__all__ = ["LIVESTOCK_PROFILE"]
