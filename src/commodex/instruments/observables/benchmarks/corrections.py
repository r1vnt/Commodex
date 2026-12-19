"""Benchmark correction and restatement handling governed by Core correction policies (Section 9)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ....core.conventions.benchmarks.corrections import BenchmarkCorrectionPolicy
from ....core.conventions.benchmarks.enums import CorrectionTreatment
from ..enums import ObservationStatus
from .enums import PublicationStatus
from .types import BenchmarkCorrectionRecord, BenchmarkObservation

__all__ = (
    "BenchmarkCorrectionPolicy",
    "BenchmarkCorrectionRecord",
    "apply_benchmark_correction",
)


def apply_benchmark_correction(
    original: BenchmarkObservation,
    *,
    corrected_value: Decimal | int | str,
    days_since_publication: int,
    policy: BenchmarkCorrectionPolicy,
    revised_at: datetime | None = None,
    reason: str = "",
) -> BenchmarkCorrectionRecord:
    """Evaluate a published benchmark correction under ``policy`` without mutating the original observation."""
    if not isinstance(original, BenchmarkObservation):
        raise TypeError("original must be a BenchmarkObservation")
    if not isinstance(policy, BenchmarkCorrectionPolicy):
        raise TypeError("policy must be a BenchmarkCorrectionPolicy")

    corrected = BenchmarkObservation(
        benchmark_id=original.benchmark_id,
        reference_date=original.reference_date,
        value=corrected_value,  # type: ignore[arg-type]
        currency=original.currency,
        quotation_unit=original.quotation_unit,
        assessment_type=original.assessment_type,
        discovery_basis=original.discovery_basis,
        status=ObservationStatus.CORRECTED,
        publication_status=PublicationStatus.CORRECTED,
        methodology_version=original.methodology_version,
        administrator=original.administrator,
        provider_id=original.provider_id,
        delivery_basis=original.delivery_basis,
        delivery_period=original.delivery_period,
        location=original.location,
        grade=original.grade,
        basis_benchmark_id=original.basis_benchmark_id,
        assessment_window=original.assessment_window,
        observed_at=original.observed_at,
        published_at=original.published_at,
        available_at=revised_at or original.available_at,
        revised_at=revised_at,
        metadata={**dict(original.metadata), "prior_value": str(original.value)},
    )

    price_delta = corrected.value - original.value
    applied = policy.should_apply_correction(
        days_since_publication=days_since_publication,
        price_delta=price_delta,
    )
    effective = corrected if applied else original
    return BenchmarkCorrectionRecord(
        original_observation=original,
        corrected_observation=corrected,
        effective_observation=effective,
        days_since_publication=days_since_publication,
        price_delta=price_delta,
        applied=applied,
        generates_true_up=applied and (
            policy.generates_true_up or policy.treatment is CorrectionTreatment.TRUE_UP_ADJUSTMENT
        ),
        requires_bilateral_agreement=policy.treatment is CorrectionTreatment.REQUIRE_BILATERAL_AGREEMENT,
        reason=reason,
    )
