"""Renewable fuel credits (RINs, LCFS, RTFCs, THG) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

RENEWABLE_FUEL_CREDITS_PROFILE: CommodityProfile = make_profile(
    profile_id="ENVIRONMENTAL.RENEWABLE_FUEL_CREDITS",
    commodity_family="renewable_fuel_credits",
    sector=CommoditySector.ENVIRONMENTAL,
    description="Schema for compliance renewable transport fuel credit specifications.",
    common_attributes=(
        ("scheme", "Fuel credit regulatory scheme (e.g. RFS, LCFS, RTFO)", "regulatory", ("scheme_id",)),
    ),
    physical_attributes=(
        ("vintage", "Credit compliance / generation vintage year", "regulatory", ("eligible_vintages",)),
        ("eligibility", "Fuel category / D-code / CI pathway eligibility", "regulatory", ("d_code", "methodology_ids")),
        ("registry", "Compliance credit transfer registry (e.g. EMTS, LRT)", "delivery", ("registry_id", "delivery_location")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference fuel credit assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("gal", "tonne"),
    typical_quotation_units=("USD/gal", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "regulatory"}),
    },
    optional_attributes=("qap_status", "separated_vs_assigned"),
)

__all__ = ["RENEWABLE_FUEL_CREDITS_PROFILE"]
