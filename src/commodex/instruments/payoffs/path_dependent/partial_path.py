"""Partial-path evaluation preserving known realised statistics alongside remaining requirements (Section 31.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus
from .base import extract_numeric_path
from .historical_state import HistoricalPathState, build_historical_path_state

__all__ = (
    "PartialPathEvaluation",
    "evaluate_partial_path",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialPathEvaluation:
    """Separates realised historical state from remaining unobserved fixing requirements."""

    path_key: str
    status: EvaluationStatus
    observed_count: int
    expected_length: int | None
    remaining_count: int | None
    historical_state: HistoricalPathState | None
    realised_weight_fraction: Decimal | None


def evaluate_partial_path(
    context: Any,
    path_key: str,
    *,
    expected_length: int,
    as_of: datetime,
    is_realised: bool = True,
) -> PartialPathEvaluation:
    """Inspect a partially observed path without fabricating unobserved future values."""
    if isinstance(expected_length, bool) or not isinstance(expected_length, int) or expected_length <= 0:
        raise ValueError("expected_length must be a positive int")
    ext = extract_numeric_path(context, path_key, expected_length=expected_length)
    n = len(ext.values)
    if n == 0:
        return PartialPathEvaluation(
            path_key=path_key,
            status=EvaluationStatus.UNRESOLVED,
            observed_count=0,
            expected_length=expected_length,
            remaining_count=expected_length,
            historical_state=None,
            realised_weight_fraction=Decimal("0"),
        )

    hs = build_historical_path_state(
        path_key=path_key,
        values=ext.values,
        as_of=as_of,
        is_realised=is_realised,
    )
    rem = max(0, expected_length - n)
    status = EvaluationStatus.COMPLETE if rem == 0 else EvaluationStatus.PARTIAL
    return PartialPathEvaluation(
        path_key=path_key,
        status=status,
        observed_count=n,
        expected_length=expected_length,
        remaining_count=rem,
        historical_state=hs,
        realised_weight_fraction=min(Decimal("1"), Decimal(n) / Decimal(expected_length)),
    )
