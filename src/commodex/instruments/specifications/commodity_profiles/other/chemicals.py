"""Industrial and specialty chemicals commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

CHEMICALS_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.CHEMICALS",
    commodity_family="chemicals",
    sector=CommoditySector.CHEMICALS,
    description="Schema for bulk industrial chemicals (methanol, caustic soda, sulphuric acid, ammonia).",
    physical_attributes=(
        ("grade", "Chemical purity grade or technical standard", "quality", ("grade_id", "purity")),
        ("location", "Delivery tank terminal, port, or pipeline point", "delivery", ("delivery_location", "location_id")),
        ("delivery_mechanism", "Physical transfer mode (in-tank, vessel, barge, rail, truck)", "delivery", ("mechanism",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference chemical price assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "m3"),
    typical_quotation_units=("USD/tonne", "EUR/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("cas_number", "water_content", "safety_classification", "packaging"),
)

__all__ = ["CHEMICALS_PROFILE"]
