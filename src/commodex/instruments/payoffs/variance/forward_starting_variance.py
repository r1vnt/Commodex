"""Forward-starting variance swap restricting realised variance to ``[window_start_date, window_end_date]`` (Section 17.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .base import extract_price_points
from .realised_variance import RealisedVarianceResult, compute_realised_variance
from .variance_swap import VarianceSwapPayoff

__all__ = ("ForwardStartingVarianceSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class ForwardStartingVarianceSwapPayoff(VarianceSwapPayoff):
    """Variance swap whose return accumulation window begins on a future ``window_start_date``."""

    window_start_date: date
    window_end_date: date | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if type(self.window_start_date) is not date:
            raise TypeError("window_start_date must be an exact civil date")
        if self.window_end_date is not None:
            if type(self.window_end_date) is not date:
                raise TypeError("window_end_date must be an exact civil date or None")
            if self.window_end_date <= self.window_start_date:
                raise ValueError("window_end_date must be strictly after window_start_date")

    def _compute_rv_result(self, context: Any) -> RealisedVarianceResult | None:
        pts = extract_price_points(context, self.series_key)
        if pts is None:
            return None
        filtered = tuple(
            p
            for p in pts
            if p.reference_date >= self.window_start_date
            and (self.window_end_date is None or p.reference_date <= self.window_end_date)
        )
        if not filtered:
            return RealisedVarianceResult(
                is_complete=False,
                is_partial=False,
                period_variance=None,
                annualised_variance=None,
                sample_count=0,
                diagnostics=(f"window_start_date={self.window_start_date.isoformat()}", "pre_window_only=True"),
            )
        return compute_realised_variance(self.series_key, filtered, self.methodology)
