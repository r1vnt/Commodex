"""Wool and natural fibres specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

WOOL_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.WOOL",
    commodity_family="wool",
    sector=CommoditySector.AGRICULTURE,
    description="Schema for greasy and clean wool specifications.",
    physical_attributes=(
        ("micron", "Fibre diameter micron grade specification", "quality", ("grade", "fibre_diameter")),
        ("clean_yield_basis", "Greasy-to-clean yield measurement basis", "quantity", ("measurement_basis", "yield_pct")),
        ("location", "Approved auction centre or wool store location", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference wool market indicator", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("kg", "tonne"),
    typical_quotation_units=("AUD/kg", "USD/kg"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("staple_length", "staple_strength", "vegetable_matter"),
)

__all__ = ["WOOL_PROFILE"]
