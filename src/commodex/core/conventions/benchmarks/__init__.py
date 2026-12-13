"""Benchmark conventions package — contractual interpretation of benchmark assessments."""

from __future__ import annotations

from .averaging import BenchmarkAveragingConvention
from .cessation import BenchmarkCessationPolicy
from .corrections import BenchmarkCorrectionPolicy
from .enums import (
    BenchmarkAssessmentType,
    BenchmarkAveragingMethod,
    CessationAction,
    CessationTrigger,
    CorrectionTreatment,
    FallbackAction,
    MethodologyType,
    ObservationStatus,
    PublicationTimingType,
    SubstitutionAdjustmentType,
    SubstitutionBasis,
)
from .fallback import BenchmarkFallbackPolicy, FallbackStep
from .identifiers import (
    BenchmarkId,
    BenchmarkIdentifierSet,
    MethodologyId,
    ProviderId,
)
from .methodology import BenchmarkMethodologyConvention
from .publication import BenchmarkPublicationConvention
from .reference import BenchmarkReference, BenchmarkSeriesBinding
from .substitution import BenchmarkSubstitutionRule
from .types import BenchmarkContext, BenchmarkConvention
from .validation import (
    BenchmarkValidationError,
    ensure_valid_benchmark_convention,
    validate_benchmark_convention,
)

__all__ = [
    "BenchmarkAssessmentType",
    "BenchmarkAveragingConvention",
    "BenchmarkAveragingMethod",
    "BenchmarkCessationPolicy",
    "BenchmarkContext",
    "BenchmarkConvention",
    "BenchmarkCorrectionPolicy",
    "BenchmarkFallbackPolicy",
    "BenchmarkId",
    "BenchmarkIdentifierSet",
    "BenchmarkMethodologyConvention",
    "BenchmarkPublicationConvention",
    "BenchmarkReference",
    "BenchmarkSeriesBinding",
    "BenchmarkSubstitutionRule",
    "BenchmarkValidationError",
    "CessationAction",
    "CessationTrigger",
    "CorrectionTreatment",
    "FallbackAction",
    "FallbackStep",
    "MethodologyId",
    "MethodologyType",
    "ObservationStatus",
    "ProviderId",
    "PublicationTimingType",
    "SubstitutionAdjustmentType",
    "SubstitutionBasis",
    "ensure_valid_benchmark_convention",
    "validate_benchmark_convention",
]
