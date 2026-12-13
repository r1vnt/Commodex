"""Enumerated vocabularies for physical commodity quality conventions."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "AssayStage",
    "CommodityQualitySector",
    "GradeMatchStatus",
    "QualityAdjustmentMode",
    "QualityMeasurementBasis",
    "RejectionAction",
]


class CommodityQualitySector(StrEnum):
    """All 19 commodity sectors with distinct physical quality dimensions."""

    CRUDE_OIL = "crude_oil"
    REFINED_PRODUCTS = "refined_products"
    NATURAL_GAS = "natural_gas"
    LNG = "lng"
    COAL = "coal"
    IRON_ORE = "iron_ore"
    COPPER_CONCENTRATES = "copper_concentrates"
    PRECIOUS_METALS = "precious_metals"
    STEEL = "steel"
    GRAINS = "grains"
    COFFEE = "coffee"
    COCOA = "cocoa"
    SUGAR = "sugar"
    COTTON = "cotton"
    DAIRY = "dairy"
    FERTILISERS = "fertilisers"
    FORESTRY = "forestry"
    WATER = "water"
    ENVIRONMENTAL_PRODUCTS = "environmental_products"


class QualityAdjustmentMode(StrEnum):
    """Contractual adjustment calculation type for quality deviations."""

    ADDITIVE_PREMIUM = "additive_premium"
    """Positive additive price adjustment for superior quality."""

    ADDITIVE_PENALTY = "additive_penalty"
    """Negative additive price adjustment for inferior quality."""

    MULTIPLICATIVE_FACTOR = "multiplicative_factor"
    """Multiplicative price or payability factor applied to base price."""

    PIECEWISE = "piecewise"
    """Band-by-band piecewise adjustment schedule."""

    THRESHOLD = "threshold"
    """Threshold-triggered flat or per-step adjustment above/below a contractual limit."""

    CUSTOM_FORMULA = "custom_formula"
    """User-defined contractual quality adjustment formula."""


class RejectionAction(StrEnum):
    """Contractual consequence when a quality measurement breaches a rejection limit."""

    REJECT = "reject"
    """Buyer may reject the cargo or lot."""

    ACCEPT_WITH_PENALTY = "accept_with_penalty"
    """Accepted subject to contractual penalty schedule."""

    DOWNGRADE = "downgrade"
    """Reclassified to a lower contractual grade."""

    NEGOTIATE = "negotiate"
    """Requires bilateral commercial resolution."""


class QualityMeasurementBasis(StrEnum):
    """Analytical or reporting basis for physical commodity quality assays."""

    AS_RECEIVED = "as_received"
    AIR_DRIED = "air_dried"
    DRY = "dry"
    DRY_ASH_FREE = "dry_ash_free"
    GROSS_CALORIFIC = "gross_calorific"
    NET_CALORIFIC = "net_calorific"
    STANDARD_CONDITIONS = "standard_conditions"
    CONTAINED_METAL = "contained_metal"
    PAYABLE_METAL = "payable_metal"
    CERTIFIED_ATTRIBUTE = "certified_attribute"


class AssayStage(StrEnum):
    """Lifecycle stage of a quality assay or laboratory certificate."""

    PROVISIONAL = "provisional"
    LOAD_PORT = "load_port"
    DISCHARGE_PORT = "discharge_port"
    UMPIRE = "umpire"
    FINAL = "final"


class GradeMatchStatus(StrEnum):
    """Evaluation status of a lot or cargo against contractual quality specifications."""

    ON_SPEC = "on_spec"
    OFF_SPEC_ADJUSTABLE = "off_spec_adjustable"
    DOWNGRADED = "downgraded"
    REJECTED = "rejected"
