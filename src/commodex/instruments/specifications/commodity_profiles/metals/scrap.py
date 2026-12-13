"""Ferrous and non-ferrous scrap metal commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

SCRAP_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.SCRAP",
    commodity_family="scrap",
    sector=CommoditySector.METALS,
    description="Schema for recycled ferrous and non-ferrous metal scrap specifications.",
    physical_attributes=(
        ("grade", "Scrap classification grade (e.g. HMS 1&2, shredded, copper birch/cliff)", "quality", ("grade_id", "purity")),
        ("contamination_limits", "Permitted non-metallic / residual element tolerances", "quality", ("impurities", "quality_spec")),
        ("location", "Delivery port, yard, or mill", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference scrap price assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne",),
    typical_quotation_units=("USD/tonne",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("sizing", "radiation_certificate", "weight_basis"),
)

__all__ = ["SCRAP_PROFILE"]
