"""Forward delivery-period benchmark assessment constructors (Section 9.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ....core.calendar.types import DeliveryPeriod
from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .assessment import create_benchmark_assessment
from .enums import BenchmarkAssessmentType
from .types import BenchmarkObservation

__all__ = ("create_forward_assessment",)


def create_forward_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    delivery_period: DeliveryPeriod | str,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    assessment_type: BenchmarkAssessmentType | str = BenchmarkAssessmentType.OUTRIGHT,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create a forward-tenor :class:`BenchmarkObservation` requiring explicit ``delivery_period`` attribution."""
    if delivery_period is None:
        raise ValueError("Forward benchmark assessment requires explicit delivery_period")
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        delivery_period=delivery_period,
        assessment_type=assessment_type,
        **kwargs,
    )
