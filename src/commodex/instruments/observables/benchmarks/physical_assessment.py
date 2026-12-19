"""Physical commodity cargo/grade/location benchmark assessment constructors (Section 9.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ....core.calendar.types import DeliveryPeriod
from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .assessment import create_benchmark_assessment
from .enums import BenchmarkAssessmentType, DeliveryBasis
from .types import BenchmarkObservation

__all__ = ("create_physical_assessment",)


def create_physical_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    delivery_basis: DeliveryBasis | str,
    location: str,
    grade: str | None = None,
    delivery_period: DeliveryPeriod | str | None = None,
    assessment_type: BenchmarkAssessmentType | str = BenchmarkAssessmentType.OUTRIGHT,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create a physical-market :class:`BenchmarkObservation` with mandatory delivery basis and location."""
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        delivery_basis=delivery_basis,
        location=location,
        grade=grade,
        delivery_period=delivery_period,
        assessment_type=assessment_type,
        **kwargs,
    )
