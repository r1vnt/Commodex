"""Cross-frequency observation alignment (e.g. hourly power to daily buckets) (Section 38)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ..types import ObservationWindow
from .types import AlignableObservation, _req_utc

__all__ = (
    "FrequencyAggregationMode",
    "FrequencyAlignedBucket",
    "align_frequency",
)


class FrequencyAggregationMode(StrEnum):
    """Exact Decimal aggregation rule when downsampling higher-frequency observations into target buckets."""

    MEAN = "mean"
    SUM = "sum"
    FIRST = "first"
    LAST = "last"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"


@dataclass(frozen=True, slots=True, kw_only=True)
class FrequencyAlignedBucket:
    """Downsampled observation aligned to a target UTC interval ``[window.start, window.end)``."""

    window: ObservationWindow
    value: Decimal | None
    unit: str | None
    currency: str | None
    source_observation_ids: tuple[str, ...]
    aggregation_mode: FrequencyAggregationMode
    observation_count: int


def align_frequency(
    observations: Sequence[AlignableObservation],
    *,
    target_windows: Sequence[ObservationWindow],
    mode: FrequencyAggregationMode | str = FrequencyAggregationMode.MEAN,
    as_of: datetime | UTCTimestamp | None = None,
) -> tuple[FrequencyAlignedBucket, ...]:
    """Aggregate higher-frequency observations into each half-open ``[start, end)`` target window."""
    agg = mode if isinstance(mode, FrequencyAggregationMode) else FrequencyAggregationMode(str(mode))
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    obs_seq = tuple(observations)
    for o in obs_seq:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")

    buckets: list[FrequencyAlignedBucket] = []
    for win in target_windows:
        if not isinstance(win, ObservationWindow):
            raise TypeError("All target_windows must be ObservationWindow instances")
        if not isinstance(win.start, datetime) or not isinstance(win.end, datetime):
            raise TypeError("align_frequency requires instant-based ObservationWindow bounds")
        start = _req_utc(win.start, "window.start")
        end = _req_utc(win.end, "window.end")

        in_win = sorted(
            (
                o
                for o in obs_seq
                if start <= o.observed_at < end and (cutoff is None or o.knowledge_time <= cutoff)
            ),
            key=lambda o: (o.observed_at, o.observation_id),
        )
        if not in_win:
            buckets.append(
                FrequencyAlignedBucket(
                    window=win,
                    value=None,
                    unit=None,
                    currency=None,
                    source_observation_ids=(),
                    aggregation_mode=agg,
                    observation_count=0,
                )
            )
            continue

        unit = in_win[0].unit
        ccy = in_win[0].currency
        if any(o.unit != unit or o.currency != ccy for o in in_win):
            raise ValueError("Cannot aggregate observations with mismatched units or currencies")

        vals = [o.value for o in in_win]
        if agg is FrequencyAggregationMode.MEAN:
            agg_val = sum(vals, Decimal("0")) / Decimal(len(vals))
        elif agg is FrequencyAggregationMode.SUM:
            agg_val = sum(vals, Decimal("0"))
        elif agg is FrequencyAggregationMode.FIRST:
            agg_val = vals[0]
        elif agg is FrequencyAggregationMode.LAST:
            agg_val = vals[-1]
        elif agg is FrequencyAggregationMode.MINIMUM:
            agg_val = min(vals)
        else:
            agg_val = max(vals)

        buckets.append(
            FrequencyAlignedBucket(
                window=win,
                value=agg_val,
                unit=unit,
                currency=ccy,
                source_observation_ids=tuple(o.observation_id for o in in_win),
                aggregation_mode=agg,
                observation_count=len(in_win),
            )
        )
    return tuple(buckets)
