"""Oilseeds and vegetable oils (soybeans, rapeseed, palm oil, meal) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

OILSEEDS_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.OILSEEDS",
    commodity_family="oilseeds",
    sector=CommoditySector.AGRICULTURE,
    description="Schema for soybeans, canola/rapeseed, sunflower, soybean meal, and vegetable oils.",
    physical_attributes=(
        ("grade", "Oilseed or crush-product grade classification", "quality", ("grade_id",)),
        ("origin", "Permitted agricultural origin", "quality", ("origin_country",)),
        ("bushel_or_mass_basis", "Bushel or mass measurement basis", "quantity", ("measurement_basis", "quantity_unit")),
        ("delivery_eligibility", "Approved port, silo, tank, or shipping certificate rules", "delivery", ("delivery_mechanism", "delivery_location")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference oilseed or vegetable oil benchmark", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("bushel", "tonne", "lb"),
    typical_quotation_units=("USc/bushel", "USD/tonne", "USc/lb"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("oil_content", "protein", "moisture", "ffa", "gmo_status"),
)

__all__ = ["OILSEEDS_PROFILE"]
