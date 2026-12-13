"""Gemstones (rough and polished diamonds, coloured stones) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

GEMSTONES_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.GEMSTONES",
    commodity_family="gemstones",
    sector=CommoditySector.OTHER,
    description="Schema for certified gemstones and diamond parcel specifications.",
    physical_attributes=(
        ("grading_certificate", "Independent gemological grading specification (carat, colour, clarity, cut)", "quality", ("grade", "grade_id")),
        ("origin_traceability", "Provenance / Kimberley Process certification metadata", "regulatory", ("origin", "certification")),
        ("location", "Vault, bourse, or custodian depository", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference diamond/gemstone basket price index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("g",),
    typical_quotation_units=("USD/g",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("natural_vs_lab_grown", "parcel_assortment", "custodian_id"),
)

__all__ = ["GEMSTONES_PROFILE"]
