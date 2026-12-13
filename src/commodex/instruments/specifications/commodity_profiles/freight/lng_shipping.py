"""LNG carrier shipping freight specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector
from ..base import CommodityProfile, make_profile

LNG_SHIPPING_PROFILE: CommodityProfile = make_profile(
    profile_id="FREIGHT.LNG_SHIPPING",
    commodity_family="lng_shipping",
    sector=CommoditySector.FREIGHT,
    description="Schema for LNG carrier spot/term charter and LNG freight derivative specifications.",
    common_attributes=(
        ("vessel_class", "LNG carrier propulsion/size class (e.g. 174k cbm 2-stroke, TFDE, Steam)", "underlying", ("vessel_type",)),
        ("route", "LNG shipping route or basin identifier", "underlying", ("route_id",)),
        ("charter_basis", "Time-charter USD/day or round-trip voyage basis", "quotation", ("voyage_or_time_charter_basis",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference LNG freight route assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("day", "m3"),
    typical_quotation_units=("USD/day",),
    optional_attributes=("boil_off_guarantee", "ballast_bonus", "heel_retention"),
)

__all__ = ["LNG_SHIPPING_PROFILE"]
