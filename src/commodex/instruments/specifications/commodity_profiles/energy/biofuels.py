"""Biofuels and sustainable aviation fuel commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

BIOFUELS_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.BIOFUELS",
    commodity_family="biofuels",
    sector=CommoditySector.ENERGY,
    description="Schema for ethanol, biodiesel, HVO, and SAF specifications.",
    physical_attributes=(
        ("grade", "Biofuel specification grade and feedstock class", "quality", ("grade_id", "feedstock")),
        ("sustainability_certification", "Applicable sustainability / GHG-saving certification", "regulatory", ("certification", "scheme_id")),
        ("location", "Delivery terminal, port, or blending point", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference biofuel assessment or index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "m3", "gal", "bbl"),
    typical_quotation_units=("USD/tonne", "USD/gal", "EUR/m3"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("ghg_reduction_pct", "water_content", "cfpp", "density"),
)

__all__ = ["BIOFUELS_PROFILE"]
