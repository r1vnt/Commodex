"""Water rights, allocations, and water index specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

WATER_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.WATER",
    commodity_family="water",
    sector=CommoditySector.WATER,
    description="Schema for water entitlement, seasonal allocation, and water index specifications.",
    common_attributes=(
        ("entitlement_type", "Water right class (high/general security entitlement, allocation, index)", "underlying", ("entitlement", "right_class")),
        ("location", "Basin, catchment, aquifer, or trading zone identifier", "delivery", ("delivery_location", "location_id", "basin_id")),
    ),
    physical_attributes=(
        ("delivery_or_allocation", "Registry allocation transfer or physical diversion rules", "delivery", ("delivery_mechanism", "registry_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference water spot market index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("m3",),
    typical_quotation_units=("USD/m3",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery"}),
    },
    optional_attributes=("water_year", "carryover_rules", "salinity_limit", "purity"),
)

__all__ = ["WATER_PROFILE"]
