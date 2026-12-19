"""Lookback running and terminal maximum ``M_T = max_{t in W} S_t`` (Section 12)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .historical_extrema import (
    LookbackObservation,
    LookbackRevisionPolicy,
    RealisedExtrema,
    coerce_lookback_observations,
    compute_realised_extrema,
)

__all__ = (
    "compute_lookback_maximum",
    "running_maximum",
)


def compute_lookback_maximum(
    observations: Sequence[LookbackObservation | Decimal | int | str | Any],
    *,
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE,
    window_start: date | datetime | None = None,
    window_end: date | datetime | None = None,
    expected_count: int | None = None,
    future_requirements: Sequence[str] = (),
    monitoring_complete: bool = True,
    require_all_final: bool = False,
) -> RealisedExtrema:
    """Compute realised maximum ``M_T = max_{t in W} S_t`` with revision and partial-window awareness."""
    obs = coerce_lookback_observations(observations) or ()
    return compute_realised_extrema(
        obs,
        revision_policy=revision_policy,
        window_start=window_start,
        window_end=window_end,
        expected_count=expected_count,
        future_requirements=future_requirements,
        monitoring_complete=monitoring_complete,
        require_all_final=require_all_final,
    )


def running_maximum(values: Sequence[Decimal | int | str]) -> tuple[Decimal, ...]:
    """Return cumulative running maximum ``[max(S_1..S_k)]``."""
    obs = coerce_lookback_observations(values) or ()
    if not obs:
        raise ValueError("running_maximum requires at least one observation")
    best = obs[0].value
    out = [best]
    for item in obs[1:]:
        if item.value > best:
            best = item.value
        out.append(best)
    return tuple(out)
