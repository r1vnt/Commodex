"""Thermal and metallurgical coal commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

COAL_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.COAL",
    commodity_family="coal",
    sector=CommoditySector.ENERGY,
    description="Schema for thermal and coking coal specifications.",
    physical_attributes=(
        ("calorific_basis", "Net or gross calorific value specification (NAR/GAR/ADB)", "quality", ("calorific_value", "heating_value_basis")),
        ("moisture", "Total or inherent moisture threshold", "quality", ("total_moisture",)),
        ("ash", "Ash content threshold and rejection bound", "quality", ("ash_content",)),
        ("sulphur", "Sulphur content specification", "quality", ("sulfur", "sulphur_content")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference coal index (e.g. port/FOB benchmark)", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne",),
    typical_quotation_units=("USD/tonne",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("volatile_matter", "hgi", "sizing", "origin", "incoterm"),
)

__all__ = ["COAL_PROFILE"]
