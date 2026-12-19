"""Unified single-series and multi-series alignment dispatchers and diagnostics (Section 38.2 & 38.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from types import MappingProxyType

from ....core.calendar.types import UTCTimestamp
from ..types import ObservationWindow
from .asof import align_as_of
from .calendar_alignment import align_by_reference_date
from .delivery_alignment import DeliveryPeriodKey, align_by_delivery_period
from .exact import align_exact
from .interval_overlap import align_by_interval_overlap
from .nearest import align_nearest
from .next import align_next
from .previous import align_previous
from .synchronisation import SynchronisationCheckResult, check_series_synchronisation
from .tolerance import TimestampTolerance
from .types import (
    AlignableObservation,
    AlignmentDiagnostics,
    AlignmentMatch,
    AlignmentMethod,
    AlignmentResult,
    _non_negative_timedelta,
    _req_utc,
)

__all__ = (
    "AlignedMultiSeriesRow",
    "MultiSeriesAlignmentResult",
    "align_by_timestamp",
    "align_observations",
    "align_series",
    "get_unmatched_observations",
    "get_alignment_diagnostics",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignedMultiSeriesRow:
    """Single target timestamp aligned across multiple named commodity series."""

    target_timestamp: datetime
    observations: Mapping[str, AlignableObservation | None]
    matches: Mapping[str, AlignmentMatch]
    all_matched: bool
    synchronisation: SynchronisationCheckResult


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiSeriesAlignmentResult:
    """Complete immutable multi-series alignment output with per-series diagnostics."""

    method: AlignmentMethod
    series_names: tuple[str, ...]
    as_of: datetime | None
    rows: tuple[AlignedMultiSeriesRow, ...]
    per_series_results: Mapping[str, AlignmentResult]
    diagnostics: AlignmentDiagnostics


def align_by_timestamp(
    target_timestamps: Sequence[datetime | UTCTimestamp],
    observations: Sequence[AlignableObservation],
    *,
    method: AlignmentMethod | str = AlignmentMethod.AS_OF,
    as_of: datetime | UTCTimestamp | None = None,
    tolerance: TimestampTolerance | None = None,
    max_lookback: timedelta | None = None,
    allow_lookahead: bool = False,
) -> AlignmentResult:
    """Align observations to ``target_timestamps`` using the selected timestamp methodology (Section 38.3)."""
    m = method if isinstance(method, AlignmentMethod) else AlignmentMethod(str(method))
    if m is AlignmentMethod.EXACT:
        return align_exact(target_timestamps, observations, as_of=as_of)
    if m is AlignmentMethod.AS_OF:
        return align_as_of(target_timestamps, observations, as_of=as_of, max_lookback=max_lookback)
    if m is AlignmentMethod.PREVIOUS:
        return align_previous(target_timestamps, observations, as_of=as_of, max_lookback=max_lookback)
    if m is AlignmentMethod.NEXT:
        return align_next(
            target_timestamps,
            observations,
            allow_lookahead=allow_lookahead,
            as_of=as_of,
            max_lookahead=tolerance.max_forward if tolerance is not None else None,
        )
    if m is AlignmentMethod.NEAREST:
        return align_nearest(
            target_timestamps,
            observations,
            tolerance=tolerance,
            allow_future=allow_lookahead,
            as_of=as_of,
        )
    raise ValueError(f"Method {m.value!r} is not a timestamp-based alignment method")


def align_observations(
    targets: Sequence[datetime | UTCTimestamp | date | DeliveryPeriodKey | ObservationWindow],
    observations: Sequence[AlignableObservation],
    *,
    method: AlignmentMethod | str = AlignmentMethod.AS_OF,
    as_of: datetime | UTCTimestamp | None = None,
    tolerance: TimestampTolerance | None = None,
    max_lookback: timedelta | None = None,
    allow_lookahead: bool = False,
) -> AlignmentResult:
    """Unified alignment entry point supporting every Section 38.1 methodology (Section 38.3)."""
    m = method if isinstance(method, AlignmentMethod) else AlignmentMethod(str(method))
    if m is AlignmentMethod.CALENDAR:
        return align_by_reference_date(targets, observations, as_of=as_of)  # type: ignore[arg-type]
    if m is AlignmentMethod.DELIVERY_PERIOD:
        return align_by_delivery_period(targets, observations, as_of=as_of)  # type: ignore[arg-type]
    if m is AlignmentMethod.INTERVAL_OVERLAP:
        return align_by_interval_overlap(targets, observations, as_of=as_of)  # type: ignore[arg-type]
    return align_by_timestamp(
        targets,  # type: ignore[arg-type]
        observations,
        method=m,
        as_of=as_of,
        tolerance=tolerance,
        max_lookback=max_lookback,
        allow_lookahead=allow_lookahead,
    )


def align_series(
    series_map: Mapping[str, Sequence[AlignableObservation]],
    *,
    target_timestamps: Sequence[datetime | UTCTimestamp],
    method: AlignmentMethod | str = AlignmentMethod.AS_OF,
    as_of: datetime | UTCTimestamp | None = None,
    max_timestamp_spread: timedelta | None = None,
    max_lookback: timedelta | None = None,
    tolerance: TimestampTolerance | None = None,
    allow_lookahead: bool = False,
) -> MultiSeriesAlignmentResult:
    """Align multiple named commodity series onto common ``target_timestamps`` (Section 38.3).

    Enforces point-in-time cutoffs per target and checks cross-series timestamp
    and availability synchronisation (e.g. electricity/gas/carbon clean spark spread).
    """
    m = method if isinstance(method, AlignmentMethod) else AlignmentMethod(str(method))
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    max_spread = (
        _non_negative_timedelta(max_timestamp_spread, "max_timestamp_spread")
        if max_timestamp_spread is not None
        else None
    )
    names = tuple(series_map.keys())
    if not names:
        raise ValueError("series_map must contain at least one series")

    targets_utc = tuple(_req_utc(t, "target_timestamp") for t in target_timestamps)
    per_series: dict[str, AlignmentResult] = {}
    for name in names:
        per_series[name] = align_by_timestamp(
            targets_utc,
            series_map[name],
            method=m,
            as_of=cutoff,
            tolerance=tolerance,
            max_lookback=max_lookback,
            allow_lookahead=allow_lookahead,
        )

    rows: list[AlignedMultiSeriesRow] = []
    warnings: list[str] = []
    matched_rows = 0
    lookahead_excluded = 0
    tol_exceeded = 0
    max_obs_diff: timedelta | None = None

    for idx, t in enumerate(targets_utc):
        row_matches = {name: per_series[name].matches[idx] for name in names}
        row_obs = {name: row_matches[name].matched_observation for name in names}
        all_matched = all(v is not None for v in row_obs.values())
        if all_matched:
            matched_rows += 1

        eff_cutoff = min(t, cutoff) if (m is AlignmentMethod.AS_OF and cutoff is not None) else (
            t if m is AlignmentMethod.AS_OF else cutoff
        )
        sync = check_series_synchronisation(
            row_obs,
            max_timestamp_spread=max_spread,
            as_of=eff_cutoff,
        )
        if sync.observation_time_spread is not None:
            if max_obs_diff is None or sync.observation_time_spread > max_obs_diff:
                max_obs_diff = sync.observation_time_spread
        if not sync.is_synchronised and all_matched:
            warnings.append(f"{t.isoformat()}: {sync.reason}")

        rows.append(
            AlignedMultiSeriesRow(
                target_timestamp=t,
                observations=MappingProxyType(row_obs),
                matches=MappingProxyType(row_matches),
                all_matched=all_matched,
                synchronisation=sync,
            )
        )

    for res in per_series.values():
        lookahead_excluded += res.diagnostics.lookahead_excluded_count
        tol_exceeded += res.diagnostics.tolerance_exceeded_count

    diag = AlignmentDiagnostics(
        method=m,
        total_targets=len(targets_utc),
        matched_count=matched_rows,
        unmatched_count=len(targets_utc) - matched_rows,
        lookahead_excluded_count=lookahead_excluded,
        tolerance_exceeded_count=tol_exceeded,
        max_time_difference=max_obs_diff,
        has_timing_mismatch=max_obs_diff is not None and max_obs_diff > timedelta(0),
        warnings=tuple(warnings),
    )

    return MultiSeriesAlignmentResult(
        method=m,
        series_names=names,
        as_of=cutoff,
        rows=tuple(rows),
        per_series_results=MappingProxyType(per_series),
        diagnostics=diag,
    )


def get_unmatched_observations(
    result: AlignmentResult | MultiSeriesAlignmentResult,
) -> tuple[str, ...] | dict[str, tuple[str, ...]]:
    """Return unmatched target keys from a single-series or multi-series alignment result (Section 38.3)."""
    if isinstance(result, AlignmentResult):
        return result.unmatched_target_keys
    if isinstance(result, MultiSeriesAlignmentResult):
        return {name: res.unmatched_target_keys for name, res in result.per_series_results.items()}
    raise TypeError("result must be an AlignmentResult or MultiSeriesAlignmentResult")


def get_alignment_diagnostics(
    result: AlignmentResult | MultiSeriesAlignmentResult,
) -> AlignmentDiagnostics:
    """Return structured :class:`AlignmentDiagnostics` from an alignment result (Section 38.3)."""
    if isinstance(result, (AlignmentResult, MultiSeriesAlignmentResult)):
        return result.diagnostics
    raise TypeError("result must be an AlignmentResult or MultiSeriesAlignmentResult")
