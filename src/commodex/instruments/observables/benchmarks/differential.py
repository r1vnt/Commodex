"""Differential (premium/discount to basis benchmark) assessments (Section 9.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .assessment import create_benchmark_assessment
from .enums import BenchmarkAssessmentType
from .types import BenchmarkObservation

__all__ = (
    "create_differential_assessment",
    "resolve_differential_to_outright",
)


def create_differential_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    basis_benchmark_id: BenchmarkId | str,
    reference_date: date,
    differential: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create a differential :class:`BenchmarkObservation` quoted relative to ``basis_benchmark_id``."""
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=differential,
        currency=currency,
        quotation_unit=quotation_unit,
        assessment_type=BenchmarkAssessmentType.DIFFERENTIAL,
        basis_benchmark_id=basis_benchmark_id,
        **kwargs,
    )


def resolve_differential_to_outright(
    basis_observation: BenchmarkObservation,
    differential_observation: BenchmarkObservation,
) -> BenchmarkObservation:
    """Combine a basis outright benchmark and a differential assessment into an implied outright observation."""
    if not isinstance(basis_observation, BenchmarkObservation) or not isinstance(
        differential_observation, BenchmarkObservation
    ):
        raise TypeError("basis_observation and differential_observation must be BenchmarkObservation instances")
    if differential_observation.assessment_type is not BenchmarkAssessmentType.DIFFERENTIAL:
        raise ValueError("differential_observation must have assessment_type=DIFFERENTIAL")
    if (
        differential_observation.basis_benchmark_id is not None
        and differential_observation.basis_benchmark_id != basis_observation.benchmark_id
    ):
        raise ValueError(
            f"Basis mismatch: differential references {differential_observation.basis_benchmark_id!r}, "
            f"got {basis_observation.benchmark_id!r}"
        )
    if basis_observation.currency != differential_observation.currency:
        raise ValueError(
            f"Currency mismatch between basis ({basis_observation.currency}) "
            f"and differential ({differential_observation.currency})"
        )
    if basis_observation.quotation_unit.lower() != differential_observation.quotation_unit.lower():
        raise ValueError(
            f"Quotation unit mismatch between basis ({basis_observation.quotation_unit}) "
            f"and differential ({differential_observation.quotation_unit})"
        )
    if basis_observation.reference_date != differential_observation.reference_date:
        raise ValueError(
            f"Reference date mismatch: basis={basis_observation.reference_date}, "
            f"differential={differential_observation.reference_date}"
        )

    return BenchmarkObservation(
        benchmark_id=differential_observation.benchmark_id,
        reference_date=differential_observation.reference_date,
        value=basis_observation.value + differential_observation.value,
        currency=differential_observation.currency,
        quotation_unit=differential_observation.quotation_unit,
        assessment_type=BenchmarkAssessmentType.OUTRIGHT,
        discovery_basis=differential_observation.discovery_basis,
        status=differential_observation.status,
        publication_status=differential_observation.publication_status,
        methodology_version=differential_observation.methodology_version,
        administrator=differential_observation.administrator,
        provider_id=differential_observation.provider_id,
        delivery_basis=differential_observation.delivery_basis,
        delivery_period=differential_observation.delivery_period,
        location=differential_observation.location,
        grade=differential_observation.grade,
        basis_benchmark_id=basis_observation.benchmark_id,
        published_at=differential_observation.published_at or basis_observation.published_at,
        metadata={
            **dict(differential_observation.metadata),
            "basis_value": str(basis_observation.value),
            "differential_value": str(differential_observation.value),
        },
    )
