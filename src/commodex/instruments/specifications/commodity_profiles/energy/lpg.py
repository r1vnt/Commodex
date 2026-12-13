"""Liquefied petroleum gas (LPG) commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

LPG_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.LPG",
    commodity_family="lpg",
    sector=CommoditySector.ENERGY,
    description="Schema for propane, butane, and LPG mix specifications.",
    physical_attributes=(
        ("grade", "LPG grade (e.g. propane, normal butane, isobutane, commercial mix)", "quality", ("grade_id",)),
        ("location", "Delivery hub, cavern, or terminal", "delivery", ("delivery_location", "location_id")),
        ("delivery_mechanism", "Physical transfer mechanism (vessel, pipeline, rail, terminal)", "delivery", ("mechanism",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference LPG benchmark assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "bbl", "gal", "m3"),
    typical_quotation_units=("USD/tonne", "USD/gal"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("vapour_pressure", "sulphur", "moisture", "density"),
)

__all__ = ["LPG_PROFILE"]
