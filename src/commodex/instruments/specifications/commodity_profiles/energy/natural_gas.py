"""Natural gas commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

NATURAL_GAS_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.NATURAL_GAS",
    commodity_family="natural_gas",
    sector=CommoditySector.ENERGY,
    description="Schema for pipeline and hub natural gas product specifications.",
    physical_attributes=(
        ("hub", "Delivery hub, balancing zone, or pipeline point", "delivery", ("delivery_location", "location_id")),
        ("rate", "Contracted daily/hourly delivery flow rate", "quantity", ("flow_rate", "daily_quantity")),
        ("gas_day", "Gas-day boundary and operational calendar convention", "delivery", ("gas_day_convention", "delivery_calendar_id")),
        ("calorific_basis", "GCV/HHV or NCV/LHV calorific value basis", "quality", ("heating_value_basis", "calorific_value")),
        ("flow_profile", "Flat, shaped, or swing delivery flow profile", "delivery", ("delivery_profile",)),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference gas hub index or settlement price", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("MMBtu", "MWh", "therm", "GJ", "m3"),
    typical_quotation_units=("USD/MMBtu", "EUR/MWh", "GBp/therm"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quantity"}),
    },
    optional_attributes=("wobbe_index", "reference_conditions", "swing", "take_or_pay", "nomination_deadline"),
)

__all__ = ["NATURAL_GAS_PROFILE"]
