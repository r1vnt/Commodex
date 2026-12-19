"""Physical commodity quality and assay observables package (Section 18).

Supplies measured quality attributes, laboratory assays, multi/composite sample provenance,
wet/dry basis conversions, laboratory uncertainty, explicit below-detection-limit (< LOD)
and above-quantification-limit (> ULOQ) censoring, dispute tracking, certification status,
and audited lab corrections. Contractual quality limits remain in Specifications.
"""

from __future__ import annotations

from .assay import (
    compare_assay_attributes,
    create_final_assay,
    create_preliminary_assay,
    create_umpire_assay,
    get_assay_attribute,
)
from .base import (
    BaseQualityObservable,
    QualityObservationRegistry,
    QualityProviderProtocol,
)
from .calorific_value import (
    create_calorific_value_observation,
    create_wobbe_index_observation,
)
from .certification import (
    create_certification_observation,
    is_certification_valid_as_of,
)
from .composition import create_composition_observation, normalise_composition
from .contaminants import create_contaminant_observation
from .corrections import apply_quality_correction
from .density import (
    api_gravity_to_specific_gravity,
    create_api_gravity_observation,
    create_density_observation,
    specific_gravity_to_api_gravity,
)
from .detection_limits import (
    create_above_quantification_limit_observation,
    create_below_detection_limit_observation,
    is_censored_observation,
    require_quantified_value,
)
from .enums import (
    AssayStage,
    CertificationStatus,
    CommodityQualitySector,
    DetectionLimitKind,
    DetectionStatus,
    GradeMatchStatus,
    InspectionStage,
    QualityAttributeCategory,
    QualityMeasurementBasis,
    QualityObservationStatus,
    SampleKind,
)
from .grading import create_grading_observation
from .inspection import create_inspection_record
from .laboratory_results import create_laboratory_result
from .measurement_basis import (
    convert_concentration_as_received_to_dry,
    convert_concentration_dry_to_as_received,
    ensure_compatible_quality_basis,
)
from .measurements import create_quality_observation, mark_observation_disputed
from .moisture import create_moisture_observation
from .purity import (
    create_precious_metal_fineness_observation,
    create_purity_observation,
    fineness_to_purity_percent,
    purity_percent_to_fineness,
)
from .sampling import (
    compute_composite_measurement,
    create_composite_sample,
    create_sample_record,
)
from .sulphur import create_sulphur_observation
from .types import (
    AssayRecord,
    CertificationObservation,
    CompositionObservation,
    DetectionLimit,
    GradingObservation,
    InspectionRecord,
    LaboratoryResultRecord,
    LaboratoryUncertainty,
    QualityCorrectionRecord,
    QualityObservation,
    SampleRecord,
)
from .uncertainty import (
    create_laboratory_uncertainty,
    measurements_consistent_within_uncertainty,
    uncertainty_interval,
)
from .validation import (
    QualityValidationIssue,
    QualityValidationResult,
    validate_assay_record,
    validate_composition_observation,
    validate_quality_observation,
)

__all__ = (
    # Enums
    "AssayStage",
    "CommodityQualitySector",
    "GradeMatchStatus",
    "QualityMeasurementBasis",
    "QualityObservationStatus",
    "DetectionStatus",
    "DetectionLimitKind",
    "SampleKind",
    "CertificationStatus",
    "InspectionStage",
    "QualityAttributeCategory",
    # Core models
    "DetectionLimit",
    "LaboratoryUncertainty",
    "QualityObservation",
    "SampleRecord",
    "AssayRecord",
    "CompositionObservation",
    "GradingObservation",
    "CertificationObservation",
    "InspectionRecord",
    "LaboratoryResultRecord",
    "QualityCorrectionRecord",
    "QualityValidationIssue",
    "QualityValidationResult",
    # External provider socket & registry
    "BaseQualityObservable",
    "QualityProviderProtocol",
    "QualityObservationRegistry",
    # Measurement, censoring, uncertainty & basis helpers
    "create_quality_observation",
    "mark_observation_disputed",
    "create_below_detection_limit_observation",
    "create_above_quantification_limit_observation",
    "is_censored_observation",
    "require_quantified_value",
    "create_laboratory_uncertainty",
    "uncertainty_interval",
    "measurements_consistent_within_uncertainty",
    "ensure_compatible_quality_basis",
    "convert_concentration_as_received_to_dry",
    "convert_concentration_dry_to_as_received",
    # Sampling, assays, lab reports, inspection & certification
    "create_sample_record",
    "create_composite_sample",
    "compute_composite_measurement",
    "create_preliminary_assay",
    "create_final_assay",
    "create_umpire_assay",
    "get_assay_attribute",
    "compare_assay_attributes",
    "create_inspection_record",
    "create_laboratory_result",
    "create_certification_observation",
    "is_certification_valid_as_of",
    # Domain quality constructors
    "create_composition_observation",
    "normalise_composition",
    "create_purity_observation",
    "create_precious_metal_fineness_observation",
    "fineness_to_purity_percent",
    "purity_percent_to_fineness",
    "create_moisture_observation",
    "create_density_observation",
    "create_api_gravity_observation",
    "api_gravity_to_specific_gravity",
    "specific_gravity_to_api_gravity",
    "create_calorific_value_observation",
    "create_wobbe_index_observation",
    "create_sulphur_observation",
    "create_contaminant_observation",
    "create_grading_observation",
    # Corrections & validation
    "apply_quality_correction",
    "validate_quality_observation",
    "validate_assay_record",
    "validate_composition_observation",
)
