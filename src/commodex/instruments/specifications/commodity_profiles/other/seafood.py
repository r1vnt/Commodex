"""Seafood and aquaculture (salmon, fishmeal, shrimp) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

SEAFOOD_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.SEAFOOD",
    commodity_family="seafood",
    sector=CommoditySector.OTHER,
    description="Schema for farmed salmon, fishmeal, fish oil, and seafood specifications.",
    physical_attributes=(
        ("species", "Seafood species and product form (HOG, fillet, fishmeal)", "quality", ("grade", "grade_id")),
        ("size_grade", "Weight class / sizing grade (e.g. 3-6 kg Superior)", "quality", ("weight_class", "grade")),
        ("location", "Delivery processing plant, cold store, or port", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference seafood spot price index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("kg", "tonne"),
    typical_quotation_units=("NOK/kg", "EUR/kg", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("fresh_vs_frozen", "origin", "sustainability_certification"),
)

__all__ = ["SEAFOOD_PROFILE"]
