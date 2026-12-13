"""Electricity / power commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

POWER_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.POWER",
    commodity_family="power",
    sector=CommoditySector.ENERGY,
    description="Schema for wholesale physical and financial electricity specifications.",
    physical_attributes=(
        ("bidding_zone", "Grid bidding zone, control area, or pricing node", "delivery", ("delivery_location", "location_id", "grid_zone")),
        ("mw_rate", "Contracted power delivery capacity rate in MW", "quantity", ("rate", "power_rate")),
        ("delivery_profile", "Load shape (baseload, peakload, off-peak, block, custom)", "delivery", ("load_profile", "flow_profile")),
        ("interval_duration", "Settlement interval granularity (hourly, half-hourly, 15-minute)", "delivery", ("settlement_interval",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference day-ahead or wholesale power price index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("MWh", "MW", "kWh"),
    typical_quotation_units=("EUR/MWh", "USD/MWh", "GBP/MWh"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quantity"}),
    },
    optional_attributes=("dst_transition_rule", "grid_operator_id", "capacity_charge_basis"),
)

__all__ = ["POWER_PROFILE"]
