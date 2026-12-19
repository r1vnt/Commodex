"""Interval-granularity conversion (e.g. 15-min -> hourly, hourly -> daily) via Core Calendar durations (Section 32)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.durations import elapsed_hours
from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)

__all__ = (
    "IntervalConversionMode",
    "convert_interval_granularity",
)

_ZERO = Decimal("0")


class IntervalConversionMode(StrEnum):
    """Rule for rolling source intervals into a target interval."""

    SUM = "sum"
    TIME_WEIGHTED_MEAN = "time_weighted_mean"


def convert_interval_granularity(
    observations: Sequence[TransformableObservation],
    *,
    target_window: ObservationWindow,
    mode: IntervalConversionMode | str = IntervalConversionMode.SUM,
    output_id: str,
) -> TransformableObservation:
    """Aggregate contiguous/contained sub-interval observations into ``target_window`` with provenance."""
    seq = tuple(observations)
    if not seq:
        raise ValueError("observations cannot be empty")
    if not isinstance(target_window, ObservationWindow):
        raise TypeError("target_window must be an ObservationWindow")

    conv_mode = mode if isinstance(mode, IntervalConversionMode) else IntervalConversionMode(str(mode).strip().lower())
    unit = seq[0].unit
    ccy = seq[0].currency
    for o in seq:
        if o.interval is None:
            raise ValueError(f"Interval conversion requires interval on {o.observation_id!r}")
        if o.unit != unit:
            raise ValueError(f"Unit mismatch in interval conversion: {unit!r} vs {o.unit!r}")
        if o.currency != ccy:
            raise ValueError(f"Currency mismatch in interval conversion: {ccy!r} vs {o.currency!r}")

    if conv_mode is IntervalConversionMode.SUM:
        for o in seq:
            if not o.is_additive:
                raise ValueError(f"Cannot sum non-additive observation {o.observation_id!r}")
        val = sum((o.value for o in seq), _ZERO)
        total_hrs = sum((elapsed_hours(o.interval.start, o.interval.end, as_decimal=True) for o in seq if o.interval), _ZERO)
    else:
        total_hrs = _ZERO
        w_sum = _ZERO
        for o in seq:
            assert o.interval is not None
            h = elapsed_hours(o.interval.start, o.interval.end, as_decimal=True)
            total_hrs += h
            w_sum += o.value * h
        if total_hrs <= _ZERO:
            raise ValueError("Total source interval hours must be strictly positive")
        val = w_sum / total_hrs

    prov = TransformationProvenance(
        transformation_kind=TransformationKind.INTERVAL_CONVERSION,
        source_observation_ids=tuple(o.observation_id for o in seq),
        source_observations=seq,
        assumptions={
            "mode": conv_mode.value,
            "source_count": len(seq),
            "source_total_hours": str(total_hrs),
            "target_start": target_window.start.isoformat(),
            "target_end": target_window.end.isoformat(),
        },
        core_engine_used="core.calendar.durations.elapsed_hours",
    )
    return TransformableObservation(
        observation_id=output_id,
        value=val,
        unit=unit,
        currency=ccy,
        timestamp=target_window.end,
        interval=target_window,
        is_rate=(conv_mode is IntervalConversionMode.TIME_WEIGHTED_MEAN and seq[0].is_rate),
        is_additive=(conv_mode is IntervalConversionMode.SUM),
        origin=ObservationOrigin.CALCULATED,
        status=seq[0].status,
        provenance=prov,
    )
