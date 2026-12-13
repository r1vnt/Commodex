"""Refined petroleum products commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

REFINED_PRODUCTS_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.REFINED_PRODUCTS",
    commodity_family="refined_products",
    sector=CommoditySector.ENERGY,
    description="Schema for gasoline, diesel, gasoil, jet fuel, fuel oil, and naphtha specifications.",
    physical_attributes=(
        ("grade", "Refined product grade or specification standard", "quality", ("grade_id", "product_grade")),
        ("sulphur", "Maximum sulphur specification", "quality", ("sulfur", "sulphur_ppm")),
        ("location", "Delivery terminal, rack, barge, or port location", "delivery", ("delivery_location", "location_id")),
        ("delivery_mechanism", "Physical transfer mechanism (barge, vessel, pipeline, terminal)", "delivery", ("mechanism",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference refined product assessment or index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("bbl", "tonne", "m3", "gal"),
    typical_quotation_units=("USD/bbl", "USD/tonne", "USD/gal"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("octane", "cetane", "flash_point", "density", "viscosity", "distillation"),
)

__all__ = ["REFINED_PRODUCTS_PROFILE"]
