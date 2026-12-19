"""Outright (flat-price) benchmark assessment constructors (Section 9.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .assessment import create_benchmark_assessment
from .enums import BenchmarkAssessmentType
from .types import BenchmarkObservation

__all__ = ("create_outright_assessment",)


def create_outright_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create an outright (flat-price) :class:`BenchmarkObservation`."""
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        assessment_type=BenchmarkAssessmentType.OUTRIGHT,
        **kwargs,
    )
