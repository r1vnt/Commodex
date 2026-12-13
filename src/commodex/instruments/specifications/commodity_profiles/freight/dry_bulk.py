"""Dry bulk maritime freight specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector
from ..base import CommodityProfile, make_profile

DRY_BULK_PROFILE: CommodityProfile = make_profile(
    profile_id="FREIGHT.DRY_BULK",
    commodity_family="dry_bulk",
    sector=CommoditySector.FREIGHT,
    description="Schema for Capesize, Panamax, Supramax, and Handysize dry bulk freight FFA and charter specifications.",
    common_attributes=(
        ("vessel_class", "Dry bulk vessel size class (Capesize, Panamax, Supramax, Handysize)", "underlying", ("vessel_type",)),
        ("route", "Voyage or time-charter route identifier", "underlying", ("route_id",)),
        ("charter_basis", "Voyage (USD/tonne) or time-charter (USD/day) quotation basis", "quotation", ("voyage_or_time_charter_basis", "freight_basis")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference dry bulk freight route index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "day"),
    typical_quotation_units=("USD/tonne", "USD/day"),
    optional_attributes=("laycan", "demurrage_rate", "despatch_rate", "cargo_stem"),
)

__all__ = ["DRY_BULK_PROFILE"]
