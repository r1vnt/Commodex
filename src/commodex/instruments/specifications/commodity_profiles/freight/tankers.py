"""Crude and product tanker freight specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector
from ..base import CommodityProfile, make_profile

TANKERS_PROFILE: CommodityProfile = make_profile(
    profile_id="FREIGHT.TANKERS",
    commodity_family="tankers",
    sector=CommoditySector.FREIGHT,
    description="Schema for dirty and clean tanker freight specifications (VLCC, Suezmax, Aframax, LR, MR).",
    common_attributes=(
        ("vessel_class", "Tanker vessel class (VLCC, Suezmax, Aframax, LR2, LR1, MR)", "underlying", ("vessel_type",)),
        ("route", "Tanker route code or load/discharge port pair", "underlying", ("route_id",)),
        ("charter_basis", "Worldscale points, lumpsum, USD/tonne, or time-charter USD/day basis", "quotation", ("voyage_or_time_charter_basis", "worldscale_basis")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference tanker freight route assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "day"),
    typical_quotation_units=("USD/tonne", "USD/day"),
    optional_attributes=("worldscale_flat_rate", "clean_vs_dirty", "laytime_hours", "demurrage_rate"),
)

__all__ = ["TANKERS_PROFILE"]
