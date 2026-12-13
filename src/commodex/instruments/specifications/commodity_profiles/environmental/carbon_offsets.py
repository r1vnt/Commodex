"""Voluntary and compliance carbon offsets specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

CARBON_OFFSETS_PROFILE: CommodityProfile = make_profile(
    profile_id="ENVIRONMENTAL.CARBON_OFFSETS",
    commodity_family="carbon_offsets",
    sector=CommoditySector.ENVIRONMENTAL,
    description="Schema for verified carbon credit and offset specifications.",
    common_attributes=(
        ("scheme", "Carbon crediting standard / scheme identifier", "regulatory", ("scheme_id", "standard_id")),
    ),
    physical_attributes=(
        ("vintage", "Eligible credit vintage years", "regulatory", ("eligible_vintages",)),
        ("eligibility", "Methodology, project type, and CORSIA/CCP eligibility tags", "regulatory", ("methodology_ids", "project_type")),
        ("registry", "Carbon credit registry for transfer or retirement", "delivery", ("registry_id", "delivery_location")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference voluntary carbon benchmark or standardised contract index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne",),
    typical_quotation_units=("USD/tonne", "EUR/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "regulatory"}),
    },
    optional_attributes=("corresponding_adjustment", "host_country", "co_benefits"),
)

__all__ = ["CARBON_OFFSETS_PROFILE"]
