"""Crude oil commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

CRUDE_OIL_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.CRUDE_OIL",
    commodity_family="crude_oil",
    sector=CommoditySector.ENERGY,
    description="Schema for physical and financial crude oil specifications.",
    physical_attributes=(
        ("grade", "Crude oil stream or grade identifier", "quality", ("grade_id", "crude_grade")),
        ("api_gravity", "API gravity quality specification", "quality", ("api",)),
        ("sulphur", "Sulphur content specification", "quality", ("sulfur", "sulphur_content")),
        ("location", "Contractual delivery hub, terminal, or port", "delivery", ("delivery_location", "location_id")),
        ("delivery_mechanism", "Physical discharge mechanism (pipeline, vessel, terminal)", "delivery", ("mechanism",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference crude benchmark or settlement index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("bbl", "tonne", "m3"),
    typical_quotation_units=("USD/bbl", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("viscosity", "tan", "pour_point", "bsw", "incoterm", "cargo_size"),
)

__all__ = ["CRUDE_OIL_PROFILE"]
