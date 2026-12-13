"""Compliance carbon allowances (EU ETS, UK ETS, CCA, RGGI) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

CARBON_ALLOWANCES_PROFILE: CommodityProfile = make_profile(
    profile_id="ENVIRONMENTAL.CARBON_ALLOWANCES",
    commodity_family="carbon_allowances",
    sector=CommoditySector.ENVIRONMENTAL,
    description="Schema for compliance emissions allowance specifications.",
    common_attributes=(
        ("scheme", "Compliance emissions trading scheme identifier", "regulatory", ("scheme_id",)),
    ),
    physical_attributes=(
        ("vintage", "Eligible compliance phase or allowance vintage", "regulatory", ("eligible_vintages", "compliance_period")),
        ("eligibility", "Allowance eligibility rules (phase, aviation/stationary)", "regulatory", ("eligible_compliance_periods",)),
        ("registry", "Electronic allowance registry for title transfer", "delivery", ("registry_id", "delivery_location")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference carbon allowance settlement price or auction index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne",),
    typical_quotation_units=("EUR/tonne", "GBP/tonne", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "regulatory"}),
    },
    optional_attributes=("compliance_deadline", "banking_rules"),
)

__all__ = ["CARBON_ALLOWANCES_PROFILE"]
