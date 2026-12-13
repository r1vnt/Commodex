"""Containerized maritime freight specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector
from ..base import CommodityProfile, make_profile

CONTAINERS_PROFILE: CommodityProfile = make_profile(
    profile_id="FREIGHT.CONTAINERS",
    commodity_family="containers",
    sector=CommoditySector.FREIGHT,
    description="Schema for container freight index derivatives and slot charter specifications.",
    common_attributes=(
        ("vessel_class", "Container equipment class (FEU, TEU, reefer)", "underlying", ("container_size", "equipment_type")),
        ("route", "Container trade lane identifier", "underlying", ("route_id", "trade_lane")),
        ("charter_basis", "Per-FEU/TEU voyage rate or time-charter basis", "quotation", ("voyage_or_time_charter_basis",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference container freight index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("day",),
    typical_quotation_units=("USD/day",),
    optional_attributes=("baf_clause", "free_time_days", "demurrage_detention"),
)

__all__ = ["CONTAINERS_PROFILE"]
