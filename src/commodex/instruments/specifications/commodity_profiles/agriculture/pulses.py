"""Pulses (lentils, chickpeas, dry peas, beans) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

PULSES_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.PULSES",
    commodity_family="pulses",
    sector=CommoditySector.AGRICULTURE,
    description="Schema for pulses and legumes specifications.",
    physical_attributes=(
        ("grade", "Pulse variety and grade classification", "quality", ("grade_id",)),
        ("origin", "Crop origin and harvest year", "quality", ("origin_country",)),
        ("delivery_eligibility", "Port, container, or warehouse delivery terms", "delivery", ("delivery_location", "delivery_mechanism")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference pulse price assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "kg"),
    typical_quotation_units=("USD/tonne",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("moisture", "splits", "foreign_material", "packaging"),
)

__all__ = ["PULSES_PROFILE"]
