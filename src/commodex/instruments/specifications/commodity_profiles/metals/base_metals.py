"""Base / industrial metals commodity specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

BASE_METALS_PROFILE: CommodityProfile = make_profile(
    profile_id="METALS.BASE_METALS",
    commodity_family="base_metals",
    sector=CommoditySector.INDUSTRIAL_METALS,
    description="Schema for refined industrial metals (copper, aluminium, zinc, nickel, lead, tin).",
    physical_attributes=(
        ("purity", "Minimum chemical purity or grade standard", "quality", ("grade", "purity_pct")),
        ("shape", "Deliverable physical form (cathode, ingot, sow, T-bar, briquette)", "quality", ("form", "physical_shape")),
        ("approved_brands", "Deliverable producer brands or smelter list reference", "quality", ("brands", "brand_list_id")),
        ("lot_size", "Standard deliverable lot/warrant weight", "quantity", ("contract_size", "quantity")),
        ("warrants", "Warehouse warrant or delivery mechanism rule", "delivery", ("delivery_mechanism", "warehouse_warrant")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference metal cash/3M/official benchmark", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("tonne", "lb", "kg"),
    typical_quotation_units=("USD/tonne", "USD/lb"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("warehouse_location", "weight_tolerance", "duty_status", "responsible_sourcing"),
)

__all__ = ["BASE_METALS_PROFILE"]
