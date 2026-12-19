"""Low / high / midpoint benchmark assessment ranges (Section 9.2)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from ..enums import ObservationStatus
from .types import AssessmentRangeObservation

__all__ = (
    "AssessmentRangeObservation",
    "create_assessment_range",
    "compute_range_midpoint",
    "compute_range_width",
    "is_range_valid",
)

_TWO = Decimal("2")


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def create_assessment_range(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    low: Decimal | int | str,
    high: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    midpoint: Decimal | int | str | None = None,
    methodology_version: str | None = None,
    published_at: datetime | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    metadata: Mapping[str, Any] | None = None,
) -> AssessmentRangeObservation:
    """Create an :class:`AssessmentRangeObservation` preserving inverted ranges for explicit validation."""
    low_d = _dec(low, "low")
    high_d = _dec(high, "high")
    mid_d = _dec(midpoint, "midpoint") if midpoint is not None else (low_d + high_d) / _TWO
    return AssessmentRangeObservation(
        benchmark_id=benchmark_id,
        reference_date=reference_date,
        low=low_d,
        high=high_d,
        midpoint=mid_d,
        currency=currency,
        quotation_unit=quotation_unit,
        methodology_version=methodology_version,
        published_at=published_at,
        status=status,
        metadata=metadata if metadata is not None else {},
    )


def is_range_valid(obs: AssessmentRangeObservation) -> bool:
    """Return ``True`` iff ``low <= midpoint <= high``."""
    if not isinstance(obs, AssessmentRangeObservation):
        raise TypeError("obs must be an AssessmentRangeObservation")
    return obs.low <= obs.midpoint <= obs.high


def compute_range_midpoint(obs: AssessmentRangeObservation, *, allow_inverted: bool = False) -> Decimal:
    """Compute exact ``(low + high) / 2`` without silently swapping an inverted range."""
    if not isinstance(obs, AssessmentRangeObservation):
        raise TypeError("obs must be an AssessmentRangeObservation")
    if obs.is_inverted and not allow_inverted:
        raise ValueError(f"Assessment range is inverted (low={obs.low} > high={obs.high})")
    return (obs.low + obs.high) / _TWO


def compute_range_width(obs: AssessmentRangeObservation, *, allow_inverted: bool = False) -> Decimal:
    """Compute exact ``high - low`` width for an :class:`AssessmentRangeObservation`."""
    if not isinstance(obs, AssessmentRangeObservation):
        raise TypeError("obs must be an AssessmentRangeObservation")
    if obs.is_inverted and not allow_inverted:
        raise ValueError(f"Assessment range is inverted (low={obs.low} > high={obs.high})")
    return obs.high - obs.low
