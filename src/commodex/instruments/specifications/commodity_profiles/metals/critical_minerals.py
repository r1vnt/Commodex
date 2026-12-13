"""Critical and battery minerals (lithium, cobalt sulphate, graphite) profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

CRITICAL_MINERALS_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.CRITICAL_MINERALS",
    commodity_family="critical_minerals",
    sector=CommoditySector.CRITICAL_MINERALS,
    description="Schema for battery-grade and critical mineral specifications (lithium, nickel/cobalt salts, graphite).",
    physical_attributes=(
        ("purity", "Chemical purity / battery-grade specification", "quality", ("grade", "purity_pct")),
        ("shape", "Physical/chemical form (carbonate, hydroxide, spodumene, sulphate)", "quality", ("chemical_form", "form")),
        ("location", "Delivery port, warehouse, or refinery location", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference critical mineral PRA assessment", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "kg"),
    typical_quotation_units=("USD/kg", "USD/tonne"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("moisture", "particle_size", "impurity_limits", "esg_traceability"),
)

__all__ = ["CRITICAL_MINERALS_PROFILE"]
