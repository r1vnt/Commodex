"""Multi-series timestamp and knowledge-time synchronisation checks (Section 38.2 & 38.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from .types import AlignableObservation, _non_negative_timedelta, _req_utc

__all__ = (
    "SynchronisationCheckResult",
    "check_series_synchronisation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SynchronisationCheckResult:
    """Outcome of checking observation-time and availability-time synchronisation across series."""

    is_synchronised: bool
    observation_time_spread: timedelta | None
    availability_time_spread: timedelta | None
    max_allowed_spread: timedelta | None
    earliest_series: str | None
    latest_series: str | None
    lookahead_violations: tuple[str, ...]
    reason: str


def check_series_synchronisation(
    observations_by_series: Mapping[str, AlignableObservation | None],
    *,
    max_timestamp_spread: timedelta | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    check_availability_spread: bool = True,
) -> SynchronisationCheckResult:
    """Verify observation-time spread, availability-time spread, and point-in-time cutoff compliance."""
    max_spread = (
        _non_negative_timedelta(max_timestamp_spread, "max_timestamp_spread")
        if max_timestamp_spread is not None
        else None
    )
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None

    present = {k: v for k, v in observations_by_series.items() if v is not None}
    if not present:
        return SynchronisationCheckResult(
            is_synchronised=False,
            observation_time_spread=None,
            availability_time_spread=None,
            max_allowed_spread=max_spread,
            earliest_series=None,
            latest_series=None,
            lookahead_violations=(),
            reason="No matched observations across series",
        )

    violations: list[str] = []
    if cutoff is not None:
        for name, obs in sorted(present.items()):
            if obs.observed_at > cutoff or obs.knowledge_time > cutoff:
                violations.append(name)

    earliest_name, earliest_obs = min(present.items(), key=lambda kv: kv[1].observed_at)
    latest_name, latest_obs = max(present.items(), key=lambda kv: kv[1].observed_at)
    obs_spread = latest_obs.observed_at - earliest_obs.observed_at

    avail_times = [o.knowledge_time for o in present.values()]
    avail_spread = max(avail_times) - min(avail_times)

    reasons: list[str] = []
    synced = True
    if violations:
        synced = False
        reasons.append(f"Look-ahead cutoff violated by series: {', '.join(violations)}")
    if max_spread is not None and obs_spread > max_spread:
        synced = False
        reasons.append(f"Observation-time spread ({obs_spread}) exceeds max_timestamp_spread ({max_spread})")
    if check_availability_spread and max_spread is not None and avail_spread > max_spread:
        synced = False
        reasons.append(f"Availability-time spread ({avail_spread}) exceeds max_timestamp_spread ({max_spread})")

    return SynchronisationCheckResult(
        is_synchronised=synced,
        observation_time_spread=obs_spread,
        availability_time_spread=avail_spread,
        max_allowed_spread=max_spread,
        earliest_series=earliest_name,
        latest_series=latest_name,
        lookahead_violations=tuple(violations),
        reason="; ".join(reasons) if reasons else "All series synchronised within tolerances",
    )
