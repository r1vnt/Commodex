"""Ferrous metals (iron ore, steel HRC/rebar, coking/DRI) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

FERROUS_METALS_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.FERROUS_METALS",
    commodity_family="ferrous_metals",
    sector=CommoditySector.FERROUS_METALS,
    description="Schema for iron ore fines/lump/pellets and finished steel product specifications.",
    physical_attributes=(
        ("purity", "Iron content (Fe %) or steel chemical grade specification", "quality", ("fe_content", "grade")),
        ("shape", "Physical form (fines, lump, pellets, coil, billet, rebar)", "quality", ("form", "dimensions")),
        ("location", "Delivery port, mill, or warehouse location", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference ferrous index or CFR/FOB assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne",),
    typical_quotation_units=("USD/tonne",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("moisture", "silica", "alumina", "phosphorus", "sulphur", "dry_vs_wet_basis"),
)

__all__ = ["FERROUS_METALS_PROFILE"]
