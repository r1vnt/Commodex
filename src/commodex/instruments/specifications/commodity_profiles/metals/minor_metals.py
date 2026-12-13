"""Minor metals (cobalt, molybdenum, antimony, bismuth, tungsten) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

MINOR_METALS_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.MINOR_METALS",
    commodity_family="minor_metals",
    sector=CommoditySector.METALS,
    description="Schema for minor and specialty metals specifications.",
    physical_attributes=(
        ("purity", "Minimum metal purity or chemical specification", "quality", ("grade", "purity_pct")),
        ("shape", "Physical form (cut cathode, briquettes, powder, ingots)", "quality", ("form",)),
        ("approved_brands", "Approved producer or refiner brand list", "quality", ("brands",)),
        ("location", "Warehouse or delivery location", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference minor metal assessment or index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "kg", "lb"),
    typical_quotation_units=("USD/lb", "USD/kg", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("packaging", "origin", "duty_status", "impurity_limits"),
)

__all__ = ["MINOR_METALS_PROFILE"]
