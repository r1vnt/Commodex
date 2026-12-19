"""Realised historical extrema with irregular schedules and revision/correction handling (Section 12)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.enums import ObservationStatus
from ...specifications.identifiers import _text
from ..primitives.types import DimensionalValue, _exact_decimal

__all__ = (
    "LookbackRevisionPolicy",
    "LookbackObservation",
    "ExternalExtremaAttestation",
    "RealisedExtrema",
    "coerce_lookback_observations",
    "resolve_historical_observations",
    "compute_realised_extrema",
)


class LookbackRevisionPolicy(StrEnum):
    """How historical observation revisions/corrections are applied when computing lookback extrema."""

    LATEST_AVAILABLE = "latest_available"
    FIRST_PUBLISHED = "first_published"
    FINAL_ONLY = "final_only"


@dataclass(frozen=True, slots=True, kw_only=True)
class LookbackObservation:
    """Single lookback observation supporting irregular schedules and revision/correction lineage."""

    observation_id: str
    value: Decimal
    observed_at: datetime | None = None
    observation_date: date | None = None
    revision: int = 0
    status: ObservationStatus = ObservationStatus.FINAL
    supersedes_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        if self.observed_at is not None and (
            not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None
        ):
            raise ValueError("LookbackObservation.observed_at must be a timezone-aware UTC datetime or None")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("revision must be a non-negative int")
        st = self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status))
        object.__setattr__(self, "status", st)
        if self.supersedes_id is not None:
            object.__setattr__(self, "supersedes_id", _text(self.supersedes_id, "supersedes_id"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalExtremaAttestation:
    """Externally attested continuous or official contractual extrema (e.g. exchange high/low)."""

    attestation_id: str
    maximum: Decimal
    minimum: Decimal
    is_complete: bool = True
    source_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attestation_id", _text(self.attestation_id, "attestation_id"))
        mx = _exact_decimal(self.maximum, "maximum")
        mn = _exact_decimal(self.minimum, "minimum")
        if mx < mn:
            raise ValueError(f"ExternalExtremaAttestation.maximum ({mx}) < minimum ({mn})")
        object.__setattr__(self, "maximum", mx)
        object.__setattr__(self, "minimum", mn)


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedExtrema:
    """Realised extrema separating known max/min from future/unresolved observation requirements (Section 12)."""

    known_maximum: Decimal | None
    known_minimum: Decimal | None
    max_observation_id: str | None = None
    min_observation_id: str | None = None
    observation_count: int = 0
    expected_count: int | None = None
    future_requirements: tuple[str, ...] = ()
    is_complete: bool = True
    all_final: bool = True
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE
    superseded_ids: tuple[str, ...] = ()
    detail: str = ""

    @property
    def final_maximum(self) -> Decimal | None:
        return self.known_maximum if self.is_complete else None

    @property
    def final_minimum(self) -> Decimal | None:
        return self.known_minimum if self.is_complete else None


def coerce_lookback_observations(raw: Any, key: str = "path") -> tuple[LookbackObservation, ...] | None:
    """Coerce a sequence of ``LookbackObservation``, ``DimensionalValue``, or ``Decimal`` into observations."""
    if raw is None:
        return None
    if hasattr(raw, "points"):
        seq = raw.points
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        seq = raw
    else:
        return None

    out: list[LookbackObservation] = []
    for idx, item in enumerate(seq):
        if isinstance(item, LookbackObservation):
            out.append(item)
        elif isinstance(item, DimensionalValue):
            out.append(LookbackObservation(observation_id=f"{key}:{idx + 1}", value=item.value))
        elif hasattr(item, "value") and not isinstance(item, (Decimal, int, str)):
            oid = getattr(item, "observation_id", getattr(item, "fixing_id", f"{key}:{idx + 1}"))
            ts = getattr(item, "timestamp", getattr(item, "observed_at", None))
            dt = getattr(item, "observation_date", None)
            rev = getattr(item, "revision", 0)
            st = getattr(item, "status", ObservationStatus.FINAL)
            out.append(
                LookbackObservation(
                    observation_id=str(oid),
                    value=_exact_decimal(item.value, f"{key}[{idx}]"),
                    observed_at=ts,
                    observation_date=dt,
                    revision=rev if isinstance(rev, int) else 0,
                    status=st,
                )
            )
        else:
            out.append(LookbackObservation(observation_id=f"{key}:{idx + 1}", value=_exact_decimal(item, f"{key}[{idx}]")))
    return tuple(out)


def resolve_historical_observations(
    observations: Sequence[LookbackObservation],
    *,
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE,
    window_start: date | datetime | None = None,
    window_end: date | datetime | None = None,
) -> tuple[tuple[LookbackObservation, ...], tuple[str, ...]]:
    """Apply revision/correction rules and optional window filter; returns ``(effective_obs, superseded_ids)``."""
    # Group observations by logical key (same observation_id or supersedes chain)
    superseded: set[str] = set()
    by_id: dict[str, list[LookbackObservation]] = {}
    for obs in observations:
        if obs.status is ObservationStatus.WITHDRAWN:
            superseded.add(obs.observation_id)
            continue
        by_id.setdefault(obs.observation_id, []).append(obs)
        if obs.supersedes_id is not None and revision_policy is not LookbackRevisionPolicy.FIRST_PUBLISHED:
            superseded.add(obs.supersedes_id)

    effective: list[LookbackObservation] = []
    for oid, versions in by_id.items():
        if oid in superseded:
            continue
        if revision_policy is LookbackRevisionPolicy.FINAL_ONLY:
            eligible = [v for v in versions if v.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)]
            if not eligible:
                continue
            chosen = max(eligible, key=lambda v: v.revision)
        elif revision_policy is LookbackRevisionPolicy.FIRST_PUBLISHED:
            chosen = min(versions, key=lambda v: v.revision)
        else:
            chosen = max(versions, key=lambda v: v.revision)

        # Window filtering when specified
        if window_start is not None or window_end is not None:
            if isinstance(window_start, datetime) or isinstance(window_end, datetime):
                if chosen.observed_at is None:
                    raise ValueError("Datetime window filter requires observed_at on each LookbackObservation")
                if window_start is not None and chosen.observed_at < window_start:  # type: ignore[operator]
                    continue
                if window_end is not None and chosen.observed_at > window_end:  # type: ignore[operator]
                    continue
            else:
                d = chosen.observation_date if chosen.observation_date is not None else (
                    chosen.observed_at.date() if chosen.observed_at is not None else None
                )
                if d is None:
                    raise ValueError("Date window filter requires observation_date or observed_at")
                if window_start is not None and d < window_start:  # type: ignore[operator]
                    continue
                if window_end is not None and d > window_end:  # type: ignore[operator]
                    continue

        effective.append(chosen)

    return tuple(effective), tuple(sorted(superseded))


def compute_realised_extrema(
    observations: Sequence[LookbackObservation],
    *,
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE,
    window_start: date | datetime | None = None,
    window_end: date | datetime | None = None,
    expected_count: int | None = None,
    future_requirements: Sequence[str] = (),
    monitoring_complete: bool = True,
    require_all_final: bool = False,
) -> RealisedExtrema:
    """Compute realised maximum/minimum over eligible observations preserving partial-window metadata."""
    effective, superseded = resolve_historical_observations(
        observations,
        revision_policy=revision_policy,
        window_start=window_start,
        window_end=window_end,
    )
    fut_reqs = tuple(str(r) for r in future_requirements)

    if not effective:
        return RealisedExtrema(
            known_maximum=None,
            known_minimum=None,
            observation_count=0,
            expected_count=expected_count,
            future_requirements=fut_reqs,
            is_complete=False,
            all_final=False,
            revision_policy=revision_policy,
            superseded_ids=superseded,
            detail="no_eligible_observations",
        )

    max_obs = max(effective, key=lambda o: o.value)
    min_obs = min(effective, key=lambda o: o.value)
    all_final = all(o.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED) for o in effective)

    count_ok = expected_count is None or len(effective) >= expected_count
    is_complete = monitoring_complete and not fut_reqs and count_ok and (all_final if require_all_final else True)

    detail = "complete" if is_complete else "partial_or_unfinalised_window"
    return RealisedExtrema(
        known_maximum=max_obs.value,
        known_minimum=min_obs.value,
        max_observation_id=max_obs.observation_id,
        min_observation_id=min_obs.observation_id,
        observation_count=len(effective),
        expected_count=expected_count,
        future_requirements=fut_reqs,
        is_complete=is_complete,
        all_final=all_final,
        revision_policy=revision_policy,
        superseded_ids=superseded,
        detail=detail,
    )
