"""Renewable energy certificates (RECs, GOs, I-RECs, REGOs) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

RENEWABLE_CERTIFICATES_PROFILE: CommodityProfile = make_profile(
    profile_id="ENVIRONMENTAL.RENEWABLE_CERTIFICATES",
    commodity_family="renewable_certificates",
    sector=CommoditySector.ENVIRONMENTAL,
    description="Schema for renewable energy attribute certificates (GO, REC, I-REC, REGO).",
    common_attributes=(
        ("scheme", "Certificate scheme identifier", "regulatory", ("scheme_id",)),
    ),
    physical_attributes=(
        ("vintage", "Generation vintage year or production period", "regulatory", ("eligible_vintages", "production_period")),
        ("eligibility", "Eligible generation technology, region, and subsidy rules", "regulatory", ("technology", "methodology_ids")),
        ("registry", "Certificate issuing body and transfer registry", "delivery", ("registry_id", "delivery_location")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference renewable certificate assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("MWh",),
    typical_quotation_units=("EUR/MWh", "USD/MWh", "GBP/MWh"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "regulatory"}),
    },
    optional_attributes=("generation_country", "technology_type", "cancellation_deadline"),
)

__all__ = ["RENEWABLE_CERTIFICATES_PROFILE"]
