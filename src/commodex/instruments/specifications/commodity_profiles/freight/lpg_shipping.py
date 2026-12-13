"""LPG / VLGC maritime shipping freight specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector
from ..base import CommodityProfile, make_profile

LPG_SHIPPING_PROFILE: CommodityProfile = make_profile(
    profile_id="FREIGHT.LPG_SHIPPING",
    commodity_family="lpg_shipping",
    sector=CommoditySector.FREIGHT,
    description="Schema for VLGC and gas carrier LPG freight specifications.",
    common_attributes=(
        ("vessel_class", "LPG carrier class (VLGC, LGC, MGC, pressurized)", "underlying", ("vessel_type",)),
        ("route", "LPG freight route identifier", "underlying", ("route_id",)),
        ("charter_basis", "USD/tonne voyage or USD/day time-charter basis", "quotation", ("voyage_or_time_charter_basis",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference VLGC/LPG freight index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "day"),
    typical_quotation_units=("USD/tonne", "USD/day"),
    optional_attributes=("laycan", "demurrage_rate", "cargo_cooling"),
)

__all__ = ["LPG_SHIPPING_PROFILE"]
