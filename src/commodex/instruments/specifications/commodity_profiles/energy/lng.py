"""Liquefied natural gas (LNG) commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

LNG_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.LNG",
    commodity_family="lng",
    sector=CommoditySector.ENERGY,
    description="Schema for LNG cargo and index-linked LNG specifications.",
    physical_attributes=(
        ("cargo_quantity", "Contractual LNG cargo volume or energy quantity", "quantity", ("quantity", "lot_size")),
        ("energy_basis", "Energy measurement basis (MMBtu, HHV/LHV)", "quality", ("calorific_basis", "heating_value_basis")),
        ("composition", "Methane, nitrogen, and heavy hydrocarbon composition limits", "quality", ("gas_composition", "quality_spec")),
        ("terminal", "Loading or regasification LNG terminal", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "LNG spot or slope benchmark reference", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("MMBtu", "m3", "tonne"),
    typical_quotation_units=("USD/MMBtu",),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("boil_off_rate", "incoterm", "vessel_compatibility", "diversion_rights"),
)

__all__ = ["LNG_PROFILE"]
