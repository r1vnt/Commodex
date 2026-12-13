"""Rare earth oxides and metals commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

RARE_EARTHS_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.RARE_EARTHS",
    commodity_family="rare_earths",
    sector=CommoditySector.CRITICAL_MINERALS,
    description="Schema for rare earth oxide (REO) and rare earth metal specifications.",
    physical_attributes=(
        ("purity", "Rare earth oxide / metal purity (TREO % and individual element %)", "quality", ("grade", "treo_pct")),
        ("shape", "Oxide, carbonate, metal, or magnet alloy form", "quality", ("form", "chemical_form")),
        ("location", "Delivery warehouse or port", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference rare earth assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("kg", "tonne"),
    typical_quotation_units=("USD/kg", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("radioactivity_limit", "origin", "packaging"),
)

__all__ = ["RARE_EARTHS_PROFILE"]
