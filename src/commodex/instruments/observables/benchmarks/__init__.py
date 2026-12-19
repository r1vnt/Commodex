"""Commodity benchmark observables package (Section 9).

Provides external benchmark definition registration sockets, assessment types
(outright, differential, range, forward, physical, transaction-based, survey-based,
calculated), publication tracking, and contractual governance (corrections,
fallbacks, cessation, substitution, and external provider symbol mappings).
"""

from __future__ import annotations

from .assessment import (
    assessment_to_price_observation,
    create_benchmark_assessment,
    is_official_assessment,
)
from .assessment_range import (
    compute_range_midpoint,
    compute_range_width,
    create_assessment_range,
    is_range_valid,
)
from .base import (
    BaseBenchmarkObservable,
    BenchmarkDefinitionProviderProtocol,
    BenchmarkDefinitionRegistry,
)
from .calculated import CalculatedAssessmentInputs, create_calculated_assessment
from .cessation import (
    BenchmarkCessationPolicy,
    evaluate_cessation_response,
    is_benchmark_discontinued_as_of,
    record_cessation_notice,
)
from .corrections import BenchmarkCorrectionPolicy, apply_benchmark_correction
from .differential import create_differential_assessment, resolve_differential_to_outright
from .enums import (
    AssessmentDiscoveryBasis,
    BenchmarkAssessmentType,
    BenchmarkAveragingMethod,
    BenchmarkLifecycleStatus,
    BenchmarkSector,
    CessationAction,
    CessationTrigger,
    CoreBenchmarkObservationStatus,
    CorrectionTreatment,
    DeliveryBasis,
    FallbackAction,
    MethodologyType,
    PublicationStatus,
    PublicationTimingType,
    SubstitutionAdjustmentType,
    SubstitutionBasis,
)
from .fallback import (
    BenchmarkFallbackPolicy,
    FallbackStep,
    resolve_benchmark_fallback,
)
from .forward_assessment import create_forward_assessment
from .methodology import (
    create_methodology,
    is_methodology_effective,
    methodology_changed,
)
from .outright import create_outright_assessment
from .physical_assessment import create_physical_assessment
from .provider_mapping import ProviderMappingRegistry
from .publication import (
    is_publication_delayed,
    is_published_as_of,
    publication_delay,
    record_publication,
)
from .reference import BenchmarkObservableReference, resolve_benchmark_reference
from .substitution import BenchmarkSubstitutionRule, apply_benchmark_substitution
from .survey_based import SurveyPanelMetadata, create_survey_based_assessment
from .transaction_based import TransactionEvidence, create_transaction_based_assessment
from .types import (
    AssessmentRangeObservation,
    BenchmarkCessationNotice,
    BenchmarkCorrectionRecord,
    BenchmarkDefinition,
    BenchmarkFallbackResolution,
    BenchmarkMethodology,
    BenchmarkObservation,
    BenchmarkSubstitutionRecord,
    ProviderBenchmarkMapping,
    PublicationRecord,
)
from .validation import (
    BenchmarkValidationIssue,
    BenchmarkValidationResult,
    validate_assessment_range,
    validate_benchmark_definition,
    validate_benchmark_observation,
)

__all__ = (
    # Enums
    "BenchmarkAssessmentType",
    "BenchmarkAveragingMethod",
    "BenchmarkLifecycleStatus",
    "BenchmarkSector",
    "CessationAction",
    "CessationTrigger",
    "CoreBenchmarkObservationStatus",
    "CorrectionTreatment",
    "DeliveryBasis",
    "AssessmentDiscoveryBasis",
    "FallbackAction",
    "MethodologyType",
    "PublicationStatus",
    "PublicationTimingType",
    "SubstitutionAdjustmentType",
    "SubstitutionBasis",
    # Core types & policies
    "BenchmarkMethodology",
    "BenchmarkDefinition",
    "BenchmarkObservation",
    "AssessmentRangeObservation",
    "PublicationRecord",
    "BenchmarkCorrectionPolicy",
    "BenchmarkCorrectionRecord",
    "FallbackStep",
    "BenchmarkFallbackPolicy",
    "BenchmarkFallbackResolution",
    "BenchmarkCessationPolicy",
    "BenchmarkCessationNotice",
    "BenchmarkSubstitutionRule",
    "BenchmarkSubstitutionRecord",
    "ProviderBenchmarkMapping",
    "TransactionEvidence",
    "SurveyPanelMetadata",
    "CalculatedAssessmentInputs",
    "BenchmarkValidationIssue",
    "BenchmarkValidationResult",
    # External definition & provider-mapping sockets
    "BaseBenchmarkObservable",
    "BenchmarkDefinitionProviderProtocol",
    "BenchmarkDefinitionRegistry",
    "ProviderMappingRegistry",
    "BenchmarkObservableReference",
    "resolve_benchmark_reference",
    # Methodology & publication
    "create_methodology",
    "is_methodology_effective",
    "methodology_changed",
    "record_publication",
    "publication_delay",
    "is_publication_delayed",
    "is_published_as_of",
    # Assessment constructors & utilities
    "create_benchmark_assessment",
    "is_official_assessment",
    "assessment_to_price_observation",
    "create_assessment_range",
    "is_range_valid",
    "compute_range_midpoint",
    "compute_range_width",
    "create_outright_assessment",
    "create_differential_assessment",
    "resolve_differential_to_outright",
    "create_forward_assessment",
    "create_physical_assessment",
    "create_transaction_based_assessment",
    "create_survey_based_assessment",
    "create_calculated_assessment",
    # Governance operations
    "apply_benchmark_correction",
    "resolve_benchmark_fallback",
    "record_cessation_notice",
    "is_benchmark_discontinued_as_of",
    "evaluate_cessation_response",
    "apply_benchmark_substitution",
    # Validation
    "validate_benchmark_definition",
    "validate_benchmark_observation",
    "validate_assessment_range",
)
