"""Historical series and vintage comparison utilities (Section 41.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .types import HistoricalObservation

__all__ = (
    "HistoricalPointDifference",
    "HistoricalSeriesComparison",
    "compare_historical_series",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricalPointDifference:
    """Difference at a single ``series_key`` between two historical series/vintages."""

    series_key: str
    earlier_observation_id: str
    later_observation_id: str
    earlier_value: Decimal | None
    later_value: Decimal | None
    value_delta: Decimal | None
    revision_changed: bool
    status_changed: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoricalSeriesComparison:
    """Structured comparison between two historical series views (e.g. vintage T1 vs T2)."""

    earlier_label: str
    later_label: str
    added_keys: tuple[str, ...]
    removed_keys: tuple[str, ...]
    changed_points: tuple[HistoricalPointDifference, ...]
    unchanged_count: int
    has_differences: bool


def compare_historical_series(
    earlier: Sequence[HistoricalObservation],
    later: Sequence[HistoricalObservation],
    *,
    earlier_label: str = "earlier",
    later_label: str = "later",
) -> HistoricalSeriesComparison:
    """Compare two point-in-time historical series views across ``series_key`` (Section 41.1)."""
    e_map = {o.series_key: o for o in earlier}
    l_map = {o.series_key: o for o in later}

    added = tuple(sorted(set(l_map) - set(e_map)))
    removed = tuple(sorted(set(e_map) - set(l_map)))
    changed: list[HistoricalPointDifference] = []
    unchanged = 0

    for key in sorted(set(e_map) & set(l_map)):
        eo = e_map[key]
        lo = l_map[key]
        if eo.observation_id == lo.observation_id and eo.value == lo.value and eo.status == lo.status:
            unchanged += 1
            continue
        delta = (
            lo.value - eo.value
            if (eo.value is not None and lo.value is not None and eo.unit == lo.unit and eo.currency == lo.currency)
            else None
        )
        changed.append(
            HistoricalPointDifference(
                series_key=key,
                earlier_observation_id=eo.observation_id,
                later_observation_id=lo.observation_id,
                earlier_value=eo.value,
                later_value=lo.value,
                value_delta=delta,
                revision_changed=eo.revision_number != lo.revision_number,
                status_changed=eo.status != lo.status,
            )
        )

    return HistoricalSeriesComparison(
        earlier_label=earlier_label,
        later_label=later_label,
        added_keys=added,
        removed_keys=removed,
        changed_points=tuple(changed),
        unchanged_count=unchanged,
        has_differences=bool(added or removed or changed),
    )
