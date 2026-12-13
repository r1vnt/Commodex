"""Petrochemicals and polymers (olefins, aromatics, PE, PP, PVC) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

PETROCHEMICALS_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.PETROCHEMICALS",
    commodity_family="petrochemicals",
    sector=CommoditySector.CHEMICALS,
    description="Schema for olefins (ethylene, propylene), aromatics (benzene, PX), and polymers.",
    physical_attributes=(
        ("grade", "Petrochemical or polymer grade specification (e.g. HDPE film, PP raffia)", "quality", ("grade_id", "purity")),
        ("location", "Pipeline network, port, or warehouse delivery point", "delivery", ("delivery_location", "location_id")),
        ("delivery_mechanism", "Physical delivery mode (pipeline, vessel, rail, packaged)", "delivery", ("mechanism",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference petrochemical contract or spot assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "lb"),
    typical_quotation_units=("USD/tonne", "EUR/tonne", "USc/lb"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("melt_flow_index", "density", "origin", "packaging"),
)

__all__ = ["PETROCHEMICALS_PROFILE"]
