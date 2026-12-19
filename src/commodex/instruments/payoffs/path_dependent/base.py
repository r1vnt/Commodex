"""Shared path-extraction and rolling-statistic utilities for path-dependent payoffs (Section 16)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ..primitives.types import _exact_decimal

__all__ = (
    "PathStatisticKind",
    "PathExtractionResult",
    "extract_numeric_path",
    "compute_path_statistic",
)


class PathStatisticKind(StrEnum):
    """Supported path-dependent statistics over observation histories."""

    MAXIMUM = "maximum"
    MINIMUM = "minimum"
    MEAN = "mean"
    SUM = "sum"
    ROLLING_MAX = "rolling_max"
    ROLLING_MIN = "rolling_min"
    ROLLING_MEAN = "rolling_mean"
    ROLLING_SUM = "rolling_sum"
    MAX_DRAWDOWN = "max_drawdown"
    MAX_RUNUP = "max_runup"


@dataclass(frozen=True, slots=True, kw_only=True)
class PathExtractionResult:
    """Resolved numeric path along with explicit completeness flag."""

    values: tuple[Decimal, ...]
    is_complete: bool
    is_partial: bool
    expected_length: int | None = None


def extract_numeric_path(
    context: Any,
    path_key: str,
    *,
    expected_length: int | None = None,
) -> PathExtractionResult:
    """Extract an ordered numeric sequence from ``context`` (mapping, PayoffContext, or ObservationPath)."""
    raw: Any = None
    if isinstance(context, Mapping):
        raw = context.get(path_key)
    elif context is not None:
        snap = getattr(context, "observation_snapshot", None)
        if snap is not None and hasattr(snap, "get_series"):
            raw = snap.get_series(path_key)
        if raw is None:
            hyp = getattr(context, "hypothetical_observations", None)
            if isinstance(hyp, Mapping) and path_key in hyp:
                raw = hyp[path_key]
        if raw is None:
            params = getattr(context, "contractual_parameters", None)
            if params is not None:
                raw = params.get(path_key)
        if raw is None:
            state = getattr(context, "contractual_state", None)
            if state is not None and path_key in state.values:
                raw = state.values[path_key]

    if raw is None:
        return PathExtractionResult(values=(), is_complete=False, is_partial=False, expected_length=expected_length)

    if hasattr(raw, "points"):
        seq = [p.value for p in raw.points if getattr(p, "value", None) is not None]
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        seq = list(raw)
    else:
        raise TypeError(f"Path {path_key!r} must be a sequence or ObservationPath (got {type(raw).__name__})")

    vals = tuple(_exact_decimal(v, f"{path_key}[{i}]") for i, v in enumerate(seq))
    if not vals:
        return PathExtractionResult(values=(), is_complete=False, is_partial=False, expected_length=expected_length)

    if expected_length is not None:
        if len(vals) < expected_length:
            return PathExtractionResult(
                values=vals,
                is_complete=False,
                is_partial=True,
                expected_length=expected_length,
            )
    return PathExtractionResult(
        values=vals,
        is_complete=True,
        is_partial=False,
        expected_length=expected_length,
    )


def compute_path_statistic(
    values: Sequence[Decimal],
    kind: PathStatisticKind,
    *,
    window_size: int | None = None,
) -> Decimal:
    """Compute extrema, rolling-window statistics, accumulated sum, or max drawdown/runup."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    if not vs:
        raise ValueError("Cannot compute path statistic on an empty path")

    if kind is PathStatisticKind.MAXIMUM:
        return max(vs)
    if kind is PathStatisticKind.MINIMUM:
        return min(vs)
    if kind is PathStatisticKind.SUM:
        return sum(vs, Decimal("0"))
    if kind is PathStatisticKind.MEAN:
        return sum(vs, Decimal("0")) / Decimal(len(vs))

    if kind in (
        PathStatisticKind.ROLLING_MAX,
        PathStatisticKind.ROLLING_MIN,
        PathStatisticKind.ROLLING_MEAN,
        PathStatisticKind.ROLLING_SUM,
    ):
        if window_size is None or isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
            raise ValueError(f"{kind.value} requires positive integer window_size")
        if len(vs) < window_size:
            raise ValueError(f"Path length ({len(vs)}) is shorter than rolling window_size ({window_size})")
        windows = [vs[i : i + window_size] for i in range(len(vs) - window_size + 1)]
        if kind is PathStatisticKind.ROLLING_MAX:
            return max(sum(w, Decimal("0")) / Decimal(window_size) for w in windows)
        if kind is PathStatisticKind.ROLLING_MIN:
            return min(sum(w, Decimal("0")) / Decimal(window_size) for w in windows)
        if kind is PathStatisticKind.ROLLING_MEAN:
            # Terminal rolling window mean
            return sum(windows[-1], Decimal("0")) / Decimal(window_size)
        return max(sum(w, Decimal("0")) for w in windows)

    if kind is PathStatisticKind.MAX_DRAWDOWN:
        peak = vs[0]
        max_dd = Decimal("0")
        for v in vs[1:]:
            if v > peak:
                peak = v
            dd = peak - v
            if dd > max_dd:
                max_dd = dd
        return max_dd

    # MAX_RUNUP
    trough = vs[0]
    max_ru = Decimal("0")
    for v in vs[1:]:
        if v < trough:
            trough = v
        ru = v - trough
        if ru > max_ru:
            max_ru = ru
    return max_ru
