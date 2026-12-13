"""Dairy (milk, butter, cheese, SMP, WMP, whey) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

DAIRY_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.DAIRY",
    commodity_family="dairy",
    sector=CommoditySector.DAIRY,
    description="Schema for liquid milk and manufactured dairy product specifications.",
    physical_attributes=(
        ("product_form", "Dairy product form (butter, cheddar, SMP, WMP, anhydrous milkfat, liquid milk)", "quality", ("form", "grade")),
        ("composition", "Milkfat, protein, moisture, and solids composition", "quality", ("fat_pct", "protein_pct", "quality_spec")),
        ("measurement_basis", "Mass, hundredweight (cwt), or milk-solids measurement basis", "quantity", ("quantity_unit",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference dairy auction or composite index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "lb", "kg"),
    typical_quotation_units=("USD/tonne", "EUR/tonne", "USD/lb"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("shelf_life", "storage_temperature", "origin", "packaging"),
)

__all__ = ["DAIRY_PROFILE"]
