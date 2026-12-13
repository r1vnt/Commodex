"""Soft commodities (coffee, cocoa, sugar, cotton, orange juice) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

SOFTS_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.SOFTS",
    commodity_family="softs",
    sector=CommoditySector.AGRICULTURE,
    description="Schema for coffee, cocoa, raw/white sugar, cotton, and FCOJ specifications.",
    physical_attributes=(
        ("origin", "Deliverable producing origins and origin differentials", "quality", ("origin_country", "deliverable_origins")),
        ("quality_classification", "Commodity-specific grading (polarisation, bean count, defects, staple length)", "quality", ("grade", "grade_id")),
        ("approved_delivery_points", "Exchange-licensed ports or warehouses", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference soft commodity benchmark or settlement index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "lb", "kg"),
    typical_quotation_units=("USc/lb", "USD/tonne", "GBP/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("moisture", "bag_weight", "crop_year", "sustainability_certification"),
)

__all__ = ["SOFTS_PROFILE"]
