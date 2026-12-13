"""Mineral and metal concentrates specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

CONCENTRATES_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.CONCENTRATES",
    commodity_family="concentrates",
    sector=CommoditySector.METALS,
    description="Schema for copper, zinc, lead, nickel, and precious-bearing mineral concentrates.",
    physical_attributes=(
        ("payable_metal", "Payable metal deduction / payability schedule", "quality", ("payability", "payable_metals")),
        ("assay", "Provisional and final umpire assay rules", "quality", ("assay_rule", "final_assay")),
        ("moisture", "Wet-to-dry moisture deduction basis (WMT vs DMT)", "quality", ("moisture_pct", "dry_weight_basis")),
        ("impurity_adjustments", "Penalty/deleterious element thresholds and deduction schedule", "quality", ("penalties", "impurities")),
    ),
    cash_attributes=(
        ("benchmark_id", "Underlying payable metal benchmark and TC/RC index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "kg"),
    typical_quotation_units=("USD/tonne", "USD/lb"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "pricing"}),
    },
    optional_attributes=("treatment_charge", "refining_charge", "quotational_period", "provisional_invoice_pct"),
)

__all__ = ["CONCENTRATES_PROFILE"]
