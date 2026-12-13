"""Commodity-sector quality attribute templates across all 19 physical sectors.

Defines standard attribute identifiers and typical measurement units without
hardcoding universal acceptable quality thresholds. Contract-specific target,
minimum, maximum, adjustment, and rejection thresholds must always be supplied
explicitly by the product or contract specification.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .enums import CommodityQualitySector
from .specifications import QualitySpecification

__all__ = [
    "COMMODITY_QUALITY_PROFILES",
    "CommodityQualityProfile",
    "QualityAttributeTemplate",
    "get_commodity_quality_profile",
]


@dataclass(frozen=True, slots=True)
class QualityAttributeTemplate:
    """Threshold-free attribute definition for a commodity sector."""

    attribute_id: str
    typical_unit: str
    description: str = ""

    def to_specification(
        self,
        *,
        measurement_unit: str | None = None,
        target_value=None,
        minimum_value=None,
        maximum_value=None,
        measurement_method: str | None = None,
        adjustment_rule=None,
        rejection_rule=None,
        basis=None,
        mandatory: bool = True,
    ) -> QualitySpecification:
        """Instantiate a contract-specific :class:`QualitySpecification` with explicit thresholds."""
        return QualitySpecification(
            attribute_id=self.attribute_id,
            measurement_unit=measurement_unit or self.typical_unit,
            target_value=target_value,
            minimum_value=minimum_value,
            maximum_value=maximum_value,
            measurement_method=measurement_method,
            adjustment_rule=adjustment_rule,
            rejection_rule=rejection_rule,
            basis=basis,
            mandatory=mandatory,
            description=self.description,
        )


@dataclass(frozen=True, slots=True)
class CommodityQualityProfile:
    """Threshold-free quality attribute catalogue for a single commodity sector."""

    sector: CommodityQualitySector
    attributes: tuple[QualityAttributeTemplate, ...]
    description: str = ""

    @property
    def attribute_ids(self) -> tuple[str, ...]:
        return tuple(attr.attribute_id for attr in self.attributes)


_PROFILES: dict[CommodityQualitySector, CommodityQualityProfile] = {
    CommodityQualitySector.CRUDE_OIL: CommodityQualityProfile(
        sector=CommodityQualitySector.CRUDE_OIL,
        attributes=(
            QualityAttributeTemplate("api_gravity", "degAPI", "API gravity"),
            QualityAttributeTemplate("sulphur", "pct_wt", "Total sulphur content"),
            QualityAttributeTemplate("viscosity", "cSt", "Kinematic viscosity"),
            QualityAttributeTemplate("acidity", "mgKOH/g", "Total acid number (TAN)"),
            QualityAttributeTemplate("contaminants", "pct_vol", "BS&W, metals, and contaminants"),
        ),
        description="Crude oil quality dimensions",
    ),
    CommodityQualitySector.REFINED_PRODUCTS: CommodityQualityProfile(
        sector=CommodityQualitySector.REFINED_PRODUCTS,
        attributes=(
            QualityAttributeTemplate("sulphur", "ppm", "Sulphur concentration"),
            QualityAttributeTemplate("flash_point", "degC", "Flash point temperature"),
            QualityAttributeTemplate("octane", "RON", "Octane rating"),
            QualityAttributeTemplate("cetane", "CN", "Cetane number"),
            QualityAttributeTemplate("distillation", "degC", "Distillation boiling point profile"),
        ),
        description="Refined petroleum product quality dimensions",
    ),
    CommodityQualitySector.NATURAL_GAS: CommodityQualityProfile(
        sector=CommodityQualitySector.NATURAL_GAS,
        attributes=(
            QualityAttributeTemplate("calorific_value", "MJ/m3", "Gross or net calorific value"),
            QualityAttributeTemplate("wobbe_index", "MJ/m3", "Wobbe interchangeability index"),
            QualityAttributeTemplate("composition", "mol_pct", "Hydrocarbon and inert composition"),
            QualityAttributeTemplate("contaminants", "ppm", "H2S, total sulphur, and water dew point"),
        ),
        description="Natural gas pipeline quality dimensions",
    ),
    CommodityQualitySector.LNG: CommodityQualityProfile(
        sector=CommodityQualitySector.LNG,
        attributes=(
            QualityAttributeTemplate("energy_content", "Btu/scf", "Gross heating value"),
            QualityAttributeTemplate("density", "kg/m3", "Liquid density"),
            QualityAttributeTemplate("composition", "mol_pct", "Methane and heavier hydrocarbon fractions"),
            QualityAttributeTemplate("nitrogen", "mol_pct", "Nitrogen content"),
        ),
        description="Liquefied natural gas quality dimensions",
    ),
    CommodityQualitySector.COAL: CommodityQualityProfile(
        sector=CommodityQualitySector.COAL,
        attributes=(
            QualityAttributeTemplate("calorific_value", "kcal/kg", "Net or gross calorific value"),
            QualityAttributeTemplate("ash", "pct_wt", "Ash content"),
            QualityAttributeTemplate("moisture", "pct_wt", "Total moisture"),
            QualityAttributeTemplate("sulphur", "pct_wt", "Total sulphur"),
        ),
        description="Thermal and metallurgical coal quality dimensions",
    ),
    CommodityQualitySector.IRON_ORE: CommodityQualityProfile(
        sector=CommodityQualitySector.IRON_ORE,
        attributes=(
            QualityAttributeTemplate("iron_content", "pct_wt", "Dry Fe content"),
            QualityAttributeTemplate("silica", "pct_wt", "SiO2 impurity"),
            QualityAttributeTemplate("alumina", "pct_wt", "Al2O3 impurity"),
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture content"),
        ),
        description="Iron ore quality dimensions",
    ),
    CommodityQualitySector.COPPER_CONCENTRATES: CommodityQualityProfile(
        sector=CommodityQualitySector.COPPER_CONCENTRATES,
        attributes=(
            QualityAttributeTemplate("copper_grade", "pct_wt", "Dry copper grade"),
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture / TML"),
            QualityAttributeTemplate("impurities", "pct_wt", "Deleterious elements (As, Bi, Sb, Pb, Zn)"),
        ),
        description="Copper concentrate assay dimensions",
    ),
    CommodityQualitySector.PRECIOUS_METALS: CommodityQualityProfile(
        sector=CommodityQualitySector.PRECIOUS_METALS,
        attributes=(
            QualityAttributeTemplate("purity", "pct_wt", "Metal purity"),
            QualityAttributeTemplate("fineness", "parts_per_thousand", "Millesimal fineness"),
            QualityAttributeTemplate("weight", "troy_ounce", "Bar or lot weight"),
        ),
        description="Precious metals bullion quality dimensions",
    ),
    CommodityQualitySector.STEEL: CommodityQualityProfile(
        sector=CommodityQualitySector.STEEL,
        attributes=(
            QualityAttributeTemplate("grade", "code", "Metallurgical steel grade"),
            QualityAttributeTemplate("dimensions", "mm", "Thickness, width, and length tolerances"),
            QualityAttributeTemplate("chemical_composition", "pct_wt", "Elemental alloy composition"),
        ),
        description="Steel product quality dimensions",
    ),
    CommodityQualitySector.GRAINS: CommodityQualityProfile(
        sector=CommodityQualitySector.GRAINS,
        attributes=(
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture content"),
            QualityAttributeTemplate("protein", "pct_wt", "Protein content"),
            QualityAttributeTemplate("foreign_material", "pct_wt", "Foreign material / dockage"),
            QualityAttributeTemplate("test_weight", "kg/hL", "Bulk test weight"),
        ),
        description="Grain quality dimensions",
    ),
    CommodityQualitySector.COFFEE: CommodityQualityProfile(
        sector=CommodityQualitySector.COFFEE,
        attributes=(
            QualityAttributeTemplate("grade", "code", "Screen size and classification grade"),
            QualityAttributeTemplate("defects", "count", "Defect count per sample"),
            QualityAttributeTemplate("origin", "code", "Origin classification"),
            QualityAttributeTemplate("moisture", "pct_wt", "Bean moisture"),
        ),
        description="Coffee quality dimensions",
    ),
    CommodityQualitySector.COCOA: CommodityQualityProfile(
        sector=CommodityQualitySector.COCOA,
        attributes=(
            QualityAttributeTemplate("bean_count", "beans/100g", "Bean count per 100g"),
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture content"),
            QualityAttributeTemplate("defects", "pct_count", "Mouldy, slaty, and insect-damaged beans"),
        ),
        description="Cocoa bean quality dimensions",
    ),
    CommodityQualitySector.SUGAR: CommodityQualityProfile(
        sector=CommodityQualitySector.SUGAR,
        attributes=(
            QualityAttributeTemplate("polarisation", "degZ", "Sucrose polarisation"),
            QualityAttributeTemplate("colour", "ICUMSA", "ICUMSA colour units"),
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture content"),
        ),
        description="Raw and refined sugar quality dimensions",
    ),
    CommodityQualitySector.COTTON: CommodityQualityProfile(
        sector=CommodityQualitySector.COTTON,
        attributes=(
            QualityAttributeTemplate("staple_length", "32nds_inch", "Fibre staple length"),
            QualityAttributeTemplate("strength", "g/tex", "Fibre tensile strength"),
            QualityAttributeTemplate("micronaire", "micronaire", "Fibre fineness and maturity"),
        ),
        description="Cotton lint quality dimensions",
    ),
    CommodityQualitySector.DAIRY: CommodityQualityProfile(
        sector=CommodityQualitySector.DAIRY,
        attributes=(
            QualityAttributeTemplate("fat", "pct_wt", "Milkfat content"),
            QualityAttributeTemplate("protein", "pct_wt", "Protein content"),
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture content"),
        ),
        description="Dairy commodity quality dimensions",
    ),
    CommodityQualitySector.FERTILISERS: CommodityQualityProfile(
        sector=CommodityQualitySector.FERTILISERS,
        attributes=(
            QualityAttributeTemplate("nutrient_concentration", "pct_wt", "N-P-K active nutrient content"),
            QualityAttributeTemplate("moisture", "pct_wt", "Moisture content"),
        ),
        description="Fertiliser quality dimensions",
    ),
    CommodityQualitySector.FORESTRY: CommodityQualityProfile(
        sector=CommodityQualitySector.FORESTRY,
        attributes=(
            QualityAttributeTemplate("species", "code", "Timber species classification"),
            QualityAttributeTemplate("grade", "code", "Structural or appearance grade"),
            QualityAttributeTemplate("dimensions", "mm", "Dimensional specification"),
            QualityAttributeTemplate("moisture", "pct_wt", "Kiln-dried or green moisture content"),
        ),
        description="Forestry and lumber quality dimensions",
    ),
    CommodityQualitySector.WATER: CommodityQualityProfile(
        sector=CommodityQualitySector.WATER,
        attributes=(
            QualityAttributeTemplate("purity", "pct", "Purity specification"),
            QualityAttributeTemplate("salinity", "mg/L", "Total dissolved solids / salinity"),
            QualityAttributeTemplate("contaminants", "mg/L", "Regulated contaminant limits"),
        ),
        description="Water quality dimensions",
    ),
    CommodityQualitySector.ENVIRONMENTAL_PRODUCTS: CommodityQualityProfile(
        sector=CommodityQualitySector.ENVIRONMENTAL_PRODUCTS,
        attributes=(
            QualityAttributeTemplate("vintage", "year", "Issuance or compliance vintage year"),
            QualityAttributeTemplate("methodology", "code", "Approved carbon/environmental methodology"),
            QualityAttributeTemplate("certification", "code", "Registry or standard certification"),
            QualityAttributeTemplate("eligibility", "code", "Compliance scheme eligibility"),
        ),
        description="Carbon allowance and environmental certificate quality dimensions",
    ),
}

COMMODITY_QUALITY_PROFILES: Mapping[CommodityQualitySector, CommodityQualityProfile] = (
    MappingProxyType(_PROFILES)
)


def get_commodity_quality_profile(
    sector: CommodityQualitySector | str,
) -> CommodityQualityProfile:
    """Return the threshold-free :class:`CommodityQualityProfile` for ``sector``."""
    return COMMODITY_QUALITY_PROFILES[CommodityQualitySector(sector)]
