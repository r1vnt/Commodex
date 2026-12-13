"""Hydrogen and ammonia energy carrier specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

HYDROGEN_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.HYDROGEN",
    commodity_family="hydrogen",
    sector=CommoditySector.ENERGY,
    description="Schema for physical and derivative hydrogen specifications.",
    physical_attributes=(
        ("purity", "Hydrogen purity grade specification", "quality", ("grade", "purity_pct")),
        ("production_pathway", "Production pathway / carbon intensity certification attribute", "quality", ("carbon_intensity", "certification")),
        ("location", "Delivery pipeline point, hub, or terminal", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference hydrogen assessment or index", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("kg", "tonne", "MWh", "MMBtu"),
    typical_quotation_units=("USD/kg", "EUR/kg", "EUR/MWh"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality"}),
    },
    optional_attributes=("pressure_bar", "energy_basis", "certificate_scheme"),
)

__all__ = ["HYDROGEN_PROFILE"]
