"""Grains (wheat, corn, barley, oats, rice) commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

GRAINS_PROFILE: CommodityProfile = make_profile(
    profile_id="AGRICULTURE.GRAINS",
    commodity_family="grains",
    sector=CommoditySector.AGRICULTURE,
    description="Schema for cereal grains physical and derivative specifications.",
    physical_attributes=(
        ("grade", "Official grain grading standard (e.g. No. 2 Yellow Corn, Milling Wheat)", "quality", ("grade_id",)),
        ("origin", "Permitted crop origin or growth region", "quality", ("origin_country",)),
        ("bushel_or_mass_basis", "Volume-bushel (with test weight) or metric-mass quantity basis", "quantity", ("measurement_basis", "quantity_unit")),
        ("delivery_eligibility", "Approved elevator, port, shipping certificate, or warehouse receipt terms", "delivery", ("delivery_mechanism", "delivery_location")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference grain futures or cash index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("bushel", "tonne"),
    typical_quotation_units=("USc/bushel", "USD/tonne", "EUR/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("moisture", "protein", "test_weight", "foreign_material", "falling_number", "crop_year"),
)

__all__ = ["GRAINS_PROFILE"]
