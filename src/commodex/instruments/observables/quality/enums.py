"""Enumerations for physical commodity quality and assay observables (Section 18)."""

from __future__ import annotations

from enum import StrEnum

from ....core.conventions.quality.enums import (
    AssayStage,
    CommodityQualitySector,
    GradeMatchStatus,
    QualityMeasurementBasis,
)

__all__ = (
    # Re-exported Core quality enums
    "AssayStage",
    "CommodityQualitySector",
    "GradeMatchStatus",
    "QualityMeasurementBasis",
    # Observable-layer quality enums
    "QualityObservationStatus",
    "DetectionStatus",
    "DetectionLimitKind",
    "SampleKind",
    "CertificationStatus",
    "InspectionStage",
    "QualityAttributeCategory",
)


class QualityObservationStatus(StrEnum):
    """Lifecycle and dispute status of a laboratory or inspection quality observation."""

    PRELIMINARY = "preliminary"
    PROVISIONAL = "provisional"
    FINAL = "final"
    CORRECTED = "corrected"
    DISPUTED = "disputed"
    UMPIRE_PENDING = "umpire_pending"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class DetectionStatus(StrEnum):
    """Analytical censoring status — distinguishes < LOD and > ULOQ from exact numeric readings."""

    QUANTIFIED = "quantified"
    BELOW_DETECTION_LIMIT = "below_detection_limit"
    BELOW_QUANTIFICATION_LIMIT = "below_quantification_limit"
    ABOVE_QUANTIFICATION_LIMIT = "above_quantification_limit"
    NOT_DETECTED = "not_detected"
    TRACE = "trace"


class DetectionLimitKind(StrEnum):
    """Analytical laboratory detection or quantification boundary type."""

    METHOD_DETECTION_LIMIT = "method_detection_limit"
    INSTRUMENT_DETECTION_LIMIT = "instrument_detection_limit"
    LOWER_QUANTIFICATION_LIMIT = "lower_quantification_limit"
    UPPER_QUANTIFICATION_LIMIT = "upper_quantification_limit"
    REPORTING_LIMIT = "reporting_limit"


class SampleKind(StrEnum):
    """Physical commodity sampling methodology."""

    GRAB = "grab"
    SPOT = "spot"
    COMPOSITE = "composite"
    FLOW_PROPORTIONAL = "flow_proportional"
    RUNNING = "running"
    BOTTOM = "bottom"
    TANK_COMPOSITE = "tank_composite"
    SPLIT = "split"
    UMPIRE_SEALED = "umpire_sealed"


class CertificationStatus(StrEnum):
    """Status of an independent quality, origin, or sustainability certificate."""

    CERTIFIED = "certified"
    PENDING = "pending"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    REVOKED = "revoked"
    UNCERTIFIED = "uncertified"


class InspectionStage(StrEnum):
    """Operational stage at which physical sampling or inspection was conducted."""

    PRE_SHIPMENT = "pre_shipment"
    LOAD_PORT = "load_port"
    IN_TRANSIT = "in_transit"
    DISCHARGE_PORT = "discharge_port"
    WAREHOUSE = "warehouse"
    FINAL_SETTLEMENT = "final_settlement"


class QualityAttributeCategory(StrEnum):
    """Physical/chemical attribute classification covering all Section 18.1 commodity sectors."""

    PURITY = "purity"
    FINENESS = "fineness"
    MOISTURE = "moisture"
    DENSITY = "density"
    API_GRAVITY = "api_gravity"
    CALORIFIC_VALUE = "calorific_value"
    WOBBE_INDEX = "wobbe_index"
    SULPHUR = "sulphur"
    CONTAMINANT = "contaminant"
    COMPOSITION = "composition"
    GRADE = "grade"
    VISCOSITY = "viscosity"
    OCTANE_CETANE = "octane_cetane"
    FLASH_POINT = "flash_point"
    ACIDITY = "acidity"
    PROTEIN_FAT = "protein_fat"
    FIBRE = "fibre"
    NUTRIENT = "nutrient"
    SALINITY = "salinity"
    FERMENTATION = "fermentation"
    CUSTOM = "custom"
