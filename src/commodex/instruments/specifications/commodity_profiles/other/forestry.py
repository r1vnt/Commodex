"""Forestry, timber, lumber, and pulp specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

FORESTRY_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.FORESTRY",
    commodity_family="forestry",
    sector=CommoditySector.FORESTRY,
    description="Schema for softwood/hardwood lumber, logs, wood pellets, and NBSK/BHKP pulp.",
    physical_attributes=(
        ("species", "Timber species or pulp fibre classification", "quality", ("grade", "grade_id")),
        ("dimensions", "Lumber dimensions or pellet/bale specification", "quality", ("form", "grade")),
        ("location", "Mill, rail reloading point, port, or warehouse", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference lumber or pulp index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "m3"),
    typical_quotation_units=("USD/tonne", "USD/m3"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("moisture", "sustainability_certification", "origin"),
)

__all__ = ["FORESTRY_PROFILE"]
