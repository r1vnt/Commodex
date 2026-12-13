"""Nuclear fuel cycle (U3O8, UF6, enrichment/SWU) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CommodityProfile, make_profile

NUCLEAR_PROFILE: CommodityProfile = make_profile(
    profile_id="ENERGY.NUCLEAR",
    commodity_family="nuclear",
    sector=CommoditySector.NUCLEAR,
    description="Schema for uranium concentrates, UF6 conversion, and enrichment service specifications.",
    physical_attributes=(
        ("material_form", "Nuclear material form (U3O8, natural UF6, enriched UF6, SWU)", "quality", ("form", "grade")),
        ("assay", "Isotopic or chemical assay specification (e.g. U-235 enrichment, ASTM spec)", "quality", ("enrichment_assay", "quality_spec")),
        ("quantity_or_service_basis", "Mass (lb U3O8 / kgU) or separative work unit (SWU) basis", "quantity", ("measurement_basis", "service_basis")),
        ("location", "Approved converter or enricher book-transfer facility", "delivery", ("delivery_location", "location_id")),
    ),
    cash_attributes=(
        ("benchmark_id", "Reference uranium or SWU price indicator", "pricing", ("reference_id", "index_id")),
    ),
    typical_quantity_units=("lb", "kg"),
    typical_quotation_units=("USD/lb", "USD/kg"),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery", "quality", "quantity"}),
    },
    optional_attributes=("origin", "tails_assay", "book_transfer_account"),
)

__all__ = ["NUCLEAR_PROFILE"]
