"""Precious metals (gold, silver, platinum, palladium) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

PRECIOUS_METALS_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.PRECIOUS_METALS",
    commodity_family="precious_metals",
    sector=CommoditySector.PRECIOUS_METALS,
    description="Schema for bullion and refined precious metals specifications.",
    physical_attributes=(
        ("purity", "Minimum fineness / purity (e.g. 995.0/1000, 999.9/1000)", "quality", ("fineness", "grade")),
        ("shape", "Deliverable bar, sponge, or plate specification", "quality", ("bar_type", "form")),
        ("approved_brands", "Accredited refiner / good-delivery list reference", "quality", ("approved_refiners", "brands")),
        ("lot_size", "Contract bar or fine troy-ounce lot quantity", "quantity", ("contract_size", "weight")),
        ("warrants", "Vault account or depository warrant transfer mechanism", "delivery", ("vault_location", "delivery_mechanism")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference bullion auction or settlement benchmark", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("troy_ounce", "kg", "g"),
    typical_quotation_units=("USD/troy_ounce", "USD/g"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("allocated_vs_unallocated", "vault_id", "serial_numbering"),
)

__all__ = ["PRECIOUS_METALS_PROFILE"]
