"""Point-in-time temporal infrastructure and ALFRED-style revision resolution (Section 6).

Supports all 11 independent commodity observation time dimensions
(``reference_date``, ``observation_interval``, ``observed_at``,
``calculated_at``, ``published_at``, ``available_at``, ``received_at``,
``recorded_at``, ``revised_at``, ``effective_from``, ``effective_to``) and
strict point-in-time resolution without look-ahead bias or timestamp fabrication.

If publication or knowledge time is unavailable, this module NEVER fabricates
one: strict point-in-time queries either exclude the observation, return an
explicit ``TemporalEligibilityStatus.UNCERTAIN`` result, or raise an error
according to the configured :class:`MissingTimestampPolicy`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from enum import StrEnum
from typing import overload

from ....core.calendar.types import UTCTimestamp
from ..enums import ObservationStatus, RevisionPolicy
from ..types import (
    ObservableId,
    Observation,
    ObservationId,
    ObservationKey,
    ObservationWindow,
)

__all__ = (
    # Section 6.1 — Time dimensions & policies
    "TimeDimension",
    "KnowledgeTimeSource",
    "MissingTimestampPolicy",
    "TemporalEligibilityStatus",
    "ObservationTimestamps",
    "TemporalEligibilityResult",
    "PointInTimeResolutionResult",
    "extract_timestamps",
    # Section 6.3 — All 10 required temporal functions
    "get_observation_as_of",
    "get_first_published_observation",
    "get_latest_available_observation",
    "get_final_observation",
    "get_observation_revision",
    "get_observation_history",
    "validate_temporal_eligibility",
    "filter_by_observation_time",
    "filter_by_publication_time",
    "filter_by_knowledge_time",
)


# ---------------------------------------------------------------------------
# Section 6.1 — Time Dimensions (11) & Temporal Policies
# ---------------------------------------------------------------------------


class TimeDimension(StrEnum):
    """All 11 temporal dimensions of a commodity observation (Section 6.1)."""

    REFERENCE_DATE = "reference_date"
    OBSERVATION_INTERVAL = "observation_interval"
    OBSERVED_AT = "observed_at"
    CALCULATED_AT = "calculated_at"
    PUBLISHED_AT = "published_at"
    AVAILABLE_AT = "available_at"
    RECEIVED_AT = "received_at"
    RECORDED_AT = "recorded_at"
    REVISED_AT = "revised_at"
    EFFECTIVE_FROM = "effective_from"
    EFFECTIVE_TO = "effective_to"


class KnowledgeTimeSource(StrEnum):
    """Which timestamp represents knowledge / availability under the chosen perspective."""

    AVAILABLE_AT = "available_at"
    PUBLISHED_AT = "published_at"
    RECEIVED_AT = "received_at"
    RECORDED_AT = "recorded_at"
    BEST_KNOWN = "best_known"


class MissingTimestampPolicy(StrEnum):
    """Strict point-in-time policy when a required knowledge/publication timestamp is absent."""

    EXCLUDE = "exclude"
    UNCERTAIN = "uncertain"
    ERROR = "error"


class TemporalEligibilityStatus(StrEnum):
    """Outcome of point-in-time temporal eligibility evaluation."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationTimestamps:
    """Immutable view of all 11 Section 6.1 temporal dimensions on an observation."""

    reference_date: date | None = None
    observation_interval: ObservationWindow | None = None
    observed_at: datetime | None = None
    calculated_at: datetime | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    received_at: datetime | None = None
    recorded_at: datetime | None = None
    revised_at: datetime | None = None
    effective_from: date | datetime | None = None
    effective_to: date | datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TemporalEligibilityResult:
    """Structured result of evaluating whether an observation is temporally eligible at ``as_of``."""

    observation_id: ObservationId
    status: TemporalEligibilityStatus
    as_of: datetime | date
    knowledge_timestamp: datetime | None
    knowledge_source: KnowledgeTimeSource
    reason: str
    missing_timestamps: tuple[TimeDimension, ...] = ()

    @property
    def is_eligible(self) -> bool:
        return self.status is TemporalEligibilityStatus.ELIGIBLE

    @property
    def is_uncertain(self) -> bool:
        return self.status is TemporalEligibilityStatus.UNCERTAIN


@dataclass(frozen=True, slots=True, kw_only=True)
class PointInTimeResolutionResult:
    """Audit-ready point-in-time resolution result including explicit uncertainty reporting."""

    observation: Observation | None
    status: TemporalEligibilityStatus
    as_of: datetime | date
    revision_policy: RevisionPolicy
    evaluated_count: int
    eligible_count: int
    uncertain_observations: tuple[Observation, ...] = ()
    diagnostics: tuple[str, ...] = ()

    @property
    def is_uncertain(self) -> bool:
        return self.status is TemporalEligibilityStatus.UNCERTAIN


def extract_timestamps(observation: Observation) -> ObservationTimestamps:
    """Extract all 11 Section 6.1 temporal dimensions from an :class:`Observation` without fabrication."""
    if not isinstance(observation, Observation):
        raise TypeError("observation must be an Observation instance")
    return ObservationTimestamps(
        reference_date=observation.observation_key.observation_date,
        observation_interval=observation.observation_key.window,
        observed_at=observation.observed_at,
        calculated_at=observation.calculated_at,
        published_at=observation.published_at,
        available_at=observation.available_at,
        received_at=observation.received_at,
        recorded_at=observation.recorded_at,
        revised_at=observation.revised_at,
        effective_from=observation.effective_from,
        effective_to=observation.effective_to,
    )


# ---------------------------------------------------------------------------
# Internal temporal normalisation & lineage ordering helpers
# ---------------------------------------------------------------------------


def _coerce_cutoff(value: datetime | date, *, end_of_day: bool = True, name: str = "as_of") -> datetime:
    """Convert a timezone-aware ``datetime`` or civil ``date`` to an exact UTC cutoff.

    Naive datetimes are strictly rejected. Civil dates map to 00:00:00Z (start)
    or 23:59:59.999999Z (end-of-day cutoff) strictly for date-level queries.
    """
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    if type(value) is date:
        t = time(23, 59, 59, 999999) if end_of_day else time(0, 0, 0, 0)
        return datetime.combine(value, t, tzinfo=timezone.utc)
    raise TypeError(f"{name} must be a timezone-aware datetime or exact civil date")


def _extract_knowledge_timestamp(
    obs: Observation,
    source: KnowledgeTimeSource,
) -> tuple[datetime | None, tuple[TimeDimension, ...]]:
    """Return the observation's knowledge timestamp under ``source`` — NEVER fabricating one."""
    if source is KnowledgeTimeSource.AVAILABLE_AT:
        return (obs.available_at, () if obs.available_at is not None else (TimeDimension.AVAILABLE_AT,))
    if source is KnowledgeTimeSource.PUBLISHED_AT:
        return (obs.published_at, () if obs.published_at is not None else (TimeDimension.PUBLISHED_AT,))
    if source is KnowledgeTimeSource.RECEIVED_AT:
        return (obs.received_at, () if obs.received_at is not None else (TimeDimension.RECEIVED_AT,))
    if source is KnowledgeTimeSource.RECORDED_AT:
        return (obs.recorded_at, () if obs.recorded_at is not None else (TimeDimension.RECORDED_AT,))

    # BEST_KNOWN: explicit priority among real recorded knowledge timestamps, NEVER using observation_date!
    for ts in (obs.available_at, obs.published_at, obs.received_at, obs.recorded_at):
        if ts is not None:
            return (ts, ())
    return (
        None,
        (
            TimeDimension.AVAILABLE_AT,
            TimeDimension.PUBLISHED_AT,
            TimeDimension.RECEIVED_AT,
            TimeDimension.RECORDED_AT,
        ),
    )


def _check_effective_bounds(obs: Observation, as_of: datetime | date) -> tuple[bool, str]:
    """Check whether ``as_of`` falls within ``[obs.effective_from, obs.effective_to]`` if specified."""
    if obs.effective_from is None and obs.effective_to is None:
        return True, ""
    as_of_date = as_of.date() if isinstance(as_of, datetime) else as_of
    as_of_utc = _coerce_cutoff(as_of, end_of_day=True)

    if obs.effective_from is not None:
        if isinstance(obs.effective_from, datetime):
            if as_of_utc < obs.effective_from:
                return False, f"as_of {as_of_utc.isoformat()} precedes effective_from {obs.effective_from.isoformat()}"
        elif as_of_date < obs.effective_from:
            return False, f"as_of date {as_of_date.isoformat()} precedes effective_from {obs.effective_from.isoformat()}"

    if obs.effective_to is not None:
        if isinstance(obs.effective_to, datetime):
            if as_of_utc > obs.effective_to:
                return False, f"as_of {as_of_utc.isoformat()} exceeds effective_to {obs.effective_to.isoformat()}"
        elif as_of_date > obs.effective_to:
            return False, f"as_of date {as_of_date.isoformat()} exceeds effective_to {obs.effective_to.isoformat()}"
    return True, ""


def _filter_scope(
    observations: Iterable[Observation],
    *,
    key: ObservationKey | None = None,
    observable_id: ObservableId | str | None = None,
) -> list[Observation]:
    target_oid = ObservableId(observable_id) if observable_id is not None else None
    out: list[Observation] = []
    for obs in observations:
        if not isinstance(obs, Observation):
            raise TypeError("Expected Observation instances")
        if target_oid is not None and obs.observable_id != target_oid:
            continue
        if key is not None and obs.observation_key != key:
            continue
        out.append(obs)
    return out


def _chronological_revision_order(
    observations: Iterable[Observation],
    *,
    knowledge_source: KnowledgeTimeSource = KnowledgeTimeSource.BEST_KNOWN,
) -> tuple[Observation, ...]:
    """Order revisions chronologically, respecting ``supersedes_id`` lineage first, then timestamps."""
    items = list(observations)
    if len(items) <= 1:
        return tuple(items)

    by_id = {obs.observation_id: obs for obs in items}

    # Compute lineage depth (number of superseded ancestors within the set) with cycle guard
    depth_cache: dict[ObservationId, int] = {}

    def _depth(oid: ObservationId, seen: set[ObservationId]) -> int:
        if oid in depth_cache:
            return depth_cache[oid]
        obs = by_id[oid]
        sup = obs.supersedes_id
        if sup is None or sup not in by_id or sup in seen:
            depth_cache[oid] = 0
            return 0
        seen.add(oid)
        d = 1 + _depth(sup, seen)
        depth_cache[oid] = d
        return d

    def _sort_key(obs: Observation) -> tuple[int, int, str, int, str, str]:
        ts, _ = _extract_knowledge_timestamp(obs, knowledge_source)
        pub_ts = obs.published_at or obs.revised_at or ts
        depth = _depth(obs.observation_id, set())
        # Known timestamps sort chronologically before unknown timestamps; lineage depth breaks ties
        return (
            depth,
            0 if ts is not None else 1,
            ts.isoformat() if ts is not None else "",
            0 if pub_ts is not None else 1,
            pub_ts.isoformat() if pub_ts is not None else "",
            str(obs.observation_id),
        )

    return tuple(sorted(items, key=_sort_key))


# ---------------------------------------------------------------------------
# Section 6.3 — All 10 Required Temporal Public Functions
# ---------------------------------------------------------------------------


def validate_temporal_eligibility(
    observation: Observation,
    *,
    as_of: datetime | date,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    require_published: bool = False,
) -> TemporalEligibilityResult:
    """Validate whether ``observation`` is temporally eligible at ``as_of`` without fabricating timestamps."""
    if not isinstance(observation, Observation):
        raise TypeError("observation must be an Observation instance")
    src = (
        knowledge_source
        if isinstance(knowledge_source, KnowledgeTimeSource)
        else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    )
    cutoff = _coerce_cutoff(as_of, end_of_day=True, name="as_of")

    # 1. Explicit published_at check when required
    if require_published and observation.published_at is None:
        return TemporalEligibilityResult(
            observation_id=observation.observation_id,
            status=TemporalEligibilityStatus.UNCERTAIN,
            as_of=as_of,
            knowledge_timestamp=None,
            knowledge_source=src,
            reason="Publication timestamp (published_at) is unavailable; cannot certify eligibility without fabrication",
            missing_timestamps=(TimeDimension.PUBLISHED_AT,),
        )

    # 2. Knowledge timestamp availability check
    kts, missing_dims = _extract_knowledge_timestamp(observation, src)
    if kts is None:
        return TemporalEligibilityResult(
            observation_id=observation.observation_id,
            status=TemporalEligibilityStatus.UNCERTAIN,
            as_of=as_of,
            knowledge_timestamp=None,
            knowledge_source=src,
            reason=(
                f"Required knowledge timestamp ({src.value}) is unavailable for observation "
                f"{observation.observation_id!r}; timestamps are never fabricated"
            ),
            missing_timestamps=missing_dims,
        )

    if kts > cutoff:
        return TemporalEligibilityResult(
            observation_id=observation.observation_id,
            status=TemporalEligibilityStatus.INELIGIBLE,
            as_of=as_of,
            knowledge_timestamp=kts,
            knowledge_source=src,
            reason=f"Observation knowledge timestamp {kts.isoformat()} is after cutoff {cutoff.isoformat()}",
        )

    # 3. Applicability window check ([effective_from, effective_to])
    eff_ok, eff_reason = _check_effective_bounds(observation, as_of)
    if not eff_ok:
        return TemporalEligibilityResult(
            observation_id=observation.observation_id,
            status=TemporalEligibilityStatus.INELIGIBLE,
            as_of=as_of,
            knowledge_timestamp=kts,
            knowledge_source=src,
            reason=eff_reason,
        )

    return TemporalEligibilityResult(
        observation_id=observation.observation_id,
        status=TemporalEligibilityStatus.ELIGIBLE,
        as_of=as_of,
        knowledge_timestamp=kts,
        knowledge_source=src,
        reason=f"Observation known at {kts.isoformat()} <= {cutoff.isoformat()}",
    )


def _evaluate_pit_pool(
    candidates: list[Observation],
    *,
    as_of: datetime | date | None,
    knowledge_source: KnowledgeTimeSource,
    missing_timestamp_policy: MissingTimestampPolicy,
    require_published: bool = False,
) -> tuple[list[Observation], list[Observation], list[str]]:
    if as_of is None:
        return list(candidates), [], []

    eligible: list[Observation] = []
    uncertain: list[Observation] = []
    diagnostics: list[str] = []

    for obs in candidates:
        res = validate_temporal_eligibility(
            obs,
            as_of=as_of,
            knowledge_source=knowledge_source,
            require_published=require_published,
        )
        if res.is_eligible:
            eligible.append(obs)
        elif res.is_uncertain:
            if missing_timestamp_policy is MissingTimestampPolicy.ERROR:
                raise ValueError(res.reason)
            uncertain.append(obs)
            diagnostics.append(res.reason)
        else:
            diagnostics.append(res.reason)

    return eligible, uncertain, diagnostics


@overload
def get_observation_as_of(
    observations: Iterable[Observation],
    *,
    as_of: datetime | date,
    key: ObservationKey | None = ...,
    observable_id: ObservableId | str | None = ...,
    revision_policy: RevisionPolicy | str = ...,
    knowledge_source: KnowledgeTimeSource | str = ...,
    missing_timestamp_policy: MissingTimestampPolicy | str = ...,
    include_preliminary: bool = ...,
    include_withdrawn: bool = ...,
    pinned_revision_id: str | None = ...,
    return_result: bool = False,
) -> Observation | PointInTimeResolutionResult | None: ...


def get_observation_as_of(
    observations: Iterable[Observation],
    *,
    as_of: datetime | date,
    key: ObservationKey | None = None,
    observable_id: ObservableId | str | None = None,
    revision_policy: RevisionPolicy | str = RevisionPolicy.LATEST_AVAILABLE,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
    include_preliminary: bool = True,
    include_withdrawn: bool = False,
    pinned_revision_id: str | None = None,
    return_result: bool = False,
) -> Observation | PointInTimeResolutionResult | None:
    """Resolve an observation as of an exact knowledge cutoff without look-ahead bias (Section 6.2 & 6.3)."""
    rev_pol = revision_policy if isinstance(revision_policy, RevisionPolicy) else RevisionPolicy(str(revision_policy).strip().lower())
    k_src = knowledge_source if isinstance(knowledge_source, KnowledgeTimeSource) else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )

    scoped = _filter_scope(observations, key=key, observable_id=observable_id)
    eligible, uncertain, diags = _evaluate_pit_pool(
        scoped,
        as_of=as_of,
        knowledge_source=k_src,
        missing_timestamp_policy=m_pol,
        require_published=(rev_pol is RevisionPolicy.FIRST_PUBLISHED),
    )

    # Filter preliminary / withdrawn according to flags
    filtered: list[Observation] = []
    for obs in eligible:
        if not include_withdrawn and obs.status is ObservationStatus.WITHDRAWN:
            continue
        if not include_preliminary and obs.status in {ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL}:
            continue
        filtered.append(obs)

    ordered = _chronological_revision_order(filtered, knowledge_source=k_src)

    selected: Observation | None = None
    if rev_pol is RevisionPolicy.FIRST_PUBLISHED:
        pub_ordered = sorted(
            [o for o in ordered if o.published_at is not None],
            key=lambda o: (o.published_at.isoformat(), str(o.observation_id)),  # type: ignore[union-attr]
        )
        selected = pub_ordered[0] if pub_ordered else None
    elif rev_pol is RevisionPolicy.LATEST_AVAILABLE:
        selected = ordered[-1] if ordered else None
    elif rev_pol is RevisionPolicy.FINAL_ONLY:
        finals = [o for o in ordered if o.status in {ObservationStatus.FINAL, ObservationStatus.CORRECTED}]
        selected = finals[-1] if finals else None
    elif rev_pol is RevisionPolicy.PINNED_REVISION:
        if pinned_revision_id is None:
            raise ValueError("RevisionPolicy.PINNED_REVISION requires pinned_revision_id")
        matches = [
            o
            for o in ordered
            if o.revision_id == pinned_revision_id or str(o.observation_id) == pinned_revision_id
        ]
        selected = matches[-1] if matches else None

    if m_pol is MissingTimestampPolicy.UNCERTAIN and uncertain:
        status = TemporalEligibilityStatus.UNCERTAIN
        res = PointInTimeResolutionResult(
            observation=selected,
            status=status,
            as_of=as_of,
            revision_policy=rev_pol,
            evaluated_count=len(scoped),
            eligible_count=len(filtered),
            uncertain_observations=tuple(uncertain),
            diagnostics=tuple(diags),
        )
        return res

    if return_result:
        status = TemporalEligibilityStatus.ELIGIBLE if selected is not None else TemporalEligibilityStatus.INELIGIBLE
        return PointInTimeResolutionResult(
            observation=selected,
            status=status,
            as_of=as_of,
            revision_policy=rev_pol,
            evaluated_count=len(scoped),
            eligible_count=len(filtered),
            uncertain_observations=tuple(uncertain),
            diagnostics=tuple(diags),
        )
    return selected


def get_first_published_observation(
    observations: Iterable[Observation],
    *,
    as_of: datetime | date | None = None,
    key: ObservationKey | None = None,
    observable_id: ObservableId | str | None = None,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
    include_preliminary: bool = True,
) -> Observation | None:
    """Return the first published observation (never fabricating missing ``published_at``)."""
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    scoped = _filter_scope(observations, key=key, observable_id=observable_id)
    if as_of is not None:
        res = get_observation_as_of(
            scoped,
            as_of=as_of,
            revision_policy=RevisionPolicy.FIRST_PUBLISHED,
            knowledge_source=KnowledgeTimeSource.PUBLISHED_AT,
            missing_timestamp_policy=m_pol,
            include_preliminary=include_preliminary,
            return_result=False,
        )
        return res.observation if isinstance(res, PointInTimeResolutionResult) else res

    with_pub: list[Observation] = []
    for obs in scoped:
        if not include_preliminary and obs.status in {ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL}:
            continue
        if obs.published_at is None:
            if m_pol is MissingTimestampPolicy.ERROR:
                raise ValueError(f"Observation {obs.observation_id!r} lacks published_at")
            continue
        with_pub.append(obs)
    if not with_pub:
        return None
    with_pub.sort(key=lambda o: (o.published_at.isoformat(), str(o.observation_id)))  # type: ignore[union-attr]
    return with_pub[0]


def get_latest_available_observation(
    observations: Iterable[Observation],
    *,
    as_of: datetime | date | None = None,
    key: ObservationKey | None = None,
    observable_id: ObservableId | str | None = None,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
    include_preliminary: bool = True,
    include_withdrawn: bool = False,
) -> Observation | None:
    """Return the latest available observation, respecting optional ``as_of`` knowledge cutoff."""
    k_src = knowledge_source if isinstance(knowledge_source, KnowledgeTimeSource) else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    scoped = _filter_scope(observations, key=key, observable_id=observable_id)
    if as_of is not None:
        res = get_observation_as_of(
            scoped,
            as_of=as_of,
            revision_policy=RevisionPolicy.LATEST_AVAILABLE,
            knowledge_source=k_src,
            missing_timestamp_policy=m_pol,
            include_preliminary=include_preliminary,
            include_withdrawn=include_withdrawn,
            return_result=False,
        )
        return res.observation if isinstance(res, PointInTimeResolutionResult) else res

    filtered = [
        o
        for o in scoped
        if (include_withdrawn or o.status is not ObservationStatus.WITHDRAWN)
        and (include_preliminary or o.status not in {ObservationStatus.PRELIMINARY, ObservationStatus.PROVISIONAL})
    ]
    ordered = _chronological_revision_order(filtered, knowledge_source=k_src)
    return ordered[-1] if ordered else None


def get_final_observation(
    observations: Iterable[Observation],
    *,
    as_of: datetime | date | None = None,
    key: ObservationKey | None = None,
    observable_id: ObservableId | str | None = None,
    allow_corrected: bool = True,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
) -> Observation | None:
    """Return the final (or corrected-final) observation, excluding preliminary/provisional/withdrawn values."""
    k_src = knowledge_source if isinstance(knowledge_source, KnowledgeTimeSource) else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    scoped = _filter_scope(observations, key=key, observable_id=observable_id)
    eligible, _, _ = _evaluate_pit_pool(
        scoped,
        as_of=as_of,
        knowledge_source=k_src,
        missing_timestamp_policy=m_pol,
    )
    allowed_statuses = (
        {ObservationStatus.FINAL, ObservationStatus.CORRECTED}
        if allow_corrected
        else {ObservationStatus.FINAL}
    )
    finals = [o for o in eligible if o.status in allowed_statuses]
    ordered = _chronological_revision_order(finals, knowledge_source=k_src)
    return ordered[-1] if ordered else None


def get_observation_revision(
    observations: Iterable[Observation],
    *,
    revision_id: str | None = None,
    observation_id: ObservationId | str | None = None,
    as_of: datetime | date | None = None,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
) -> Observation | None:
    """Retrieve a specific revision by ``revision_id`` or ``observation_id``, respecting optional ``as_of``."""
    if revision_id is None and observation_id is None:
        raise ValueError("Specify revision_id or observation_id")
    k_src = knowledge_source if isinstance(knowledge_source, KnowledgeTimeSource) else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    target_obs_id = ObservationId(observation_id) if observation_id is not None else None
    matches = [
        o
        for o in observations
        if (revision_id is None or o.revision_id == revision_id)
        and (target_obs_id is None or o.observation_id == target_obs_id)
    ]
    eligible, _, _ = _evaluate_pit_pool(
        matches,
        as_of=as_of,
        knowledge_source=k_src,
        missing_timestamp_policy=m_pol,
    )
    ordered = _chronological_revision_order(eligible, knowledge_source=k_src)
    return ordered[-1] if ordered else None


def get_observation_history(
    observations: Iterable[Observation],
    *,
    key: ObservationKey | None = None,
    observable_id: ObservableId | str | None = None,
    as_of: datetime | date | None = None,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
) -> tuple[Observation, ...]:
    """Return the complete immutable chronological revision history (preserving superseded records)."""
    k_src = knowledge_source if isinstance(knowledge_source, KnowledgeTimeSource) else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    scoped = _filter_scope(observations, key=key, observable_id=observable_id)
    eligible, _, _ = _evaluate_pit_pool(
        scoped,
        as_of=as_of,
        knowledge_source=k_src,
        missing_timestamp_policy=m_pol,
    )
    return _chronological_revision_order(eligible, knowledge_source=k_src)


def filter_by_observation_time(
    observations: Iterable[Observation],
    *,
    start: datetime | date | None = None,
    end: datetime | date | None = None,
    inclusive_end: bool = True,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
) -> tuple[Observation, ...]:
    """Filter observations by observation time (``observed_at`` for instants, or key date for civil date bounds)."""
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    use_instant_bounds = isinstance(start, datetime) or isinstance(end, datetime)
    start_dt = _coerce_cutoff(start, end_of_day=False, name="start") if (start is not None and use_instant_bounds) else None
    end_dt = _coerce_cutoff(end, end_of_day=True, name="end") if (end is not None and use_instant_bounds) else None

    out: list[Observation] = []
    for obs in observations:
        if use_instant_bounds:
            ts = obs.observed_at or obs.observation_key.instant
            if ts is None:
                if m_pol is MissingTimestampPolicy.ERROR:
                    raise ValueError(f"Observation {obs.observation_id!r} lacks observed_at/instant timestamp")
                continue
            if start_dt is not None and ts < start_dt:
                continue
            if end_dt is not None and (ts > end_dt if inclusive_end else ts >= end_dt):
                continue
            out.append(obs)
        else:
            # Civil date bounds compare against observed_at.date() or observation_key reference date
            obs_date: date | None = (
                obs.observed_at.date()
                if obs.observed_at is not None
                else (
                    obs.observation_key.observation_date
                    if obs.observation_key.observation_date is not None
                    else (
                        obs.observation_key.instant.date()
                        if obs.observation_key.instant is not None
                        else (
                            obs.observation_key.window.start.date()
                            if (obs.observation_key.window is not None and isinstance(obs.observation_key.window.start, datetime))
                            else (obs.observation_key.window.start if obs.observation_key.window is not None else None)
                        )
                    )
                )
            )
            if obs_date is None:
                if m_pol is MissingTimestampPolicy.ERROR:
                    raise ValueError(f"Observation {obs.observation_id!r} has no observation date")
                continue
            if start is not None and obs_date < start:
                continue
            if end is not None and (obs_date > end if inclusive_end else obs_date >= end):
                continue
            out.append(obs)
    return tuple(out)


def filter_by_publication_time(
    observations: Iterable[Observation],
    *,
    start: datetime | date | None = None,
    end: datetime | date | None = None,
    inclusive_end: bool = True,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
) -> tuple[Observation, ...]:
    """Filter observations strictly by ``published_at`` (never fabricating missing publication timestamps)."""
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    start_dt = _coerce_cutoff(start, end_of_day=False, name="start") if start is not None else None
    end_dt = _coerce_cutoff(end, end_of_day=True, name="end") if end is not None else None

    out: list[Observation] = []
    for obs in observations:
        if obs.published_at is None:
            if m_pol is MissingTimestampPolicy.ERROR:
                raise ValueError(f"Observation {obs.observation_id!r} lacks published_at")
            continue
        if start_dt is not None and obs.published_at < start_dt:
            continue
        if end_dt is not None and (obs.published_at > end_dt if inclusive_end else obs.published_at >= end_dt):
            continue
        out.append(obs)
    return tuple(out)


def filter_by_knowledge_time(
    observations: Iterable[Observation],
    *,
    as_of: datetime | date,
    start: datetime | date | None = None,
    knowledge_source: KnowledgeTimeSource | str = KnowledgeTimeSource.BEST_KNOWN,
    missing_timestamp_policy: MissingTimestampPolicy | str = MissingTimestampPolicy.EXCLUDE,
) -> tuple[Observation, ...]:
    """Filter observations known on or before ``as_of`` (and optionally on or after ``start``)."""
    k_src = knowledge_source if isinstance(knowledge_source, KnowledgeTimeSource) else KnowledgeTimeSource(str(knowledge_source).strip().lower())
    m_pol = (
        missing_timestamp_policy
        if isinstance(missing_timestamp_policy, MissingTimestampPolicy)
        else MissingTimestampPolicy(str(missing_timestamp_policy).strip().lower())
    )
    start_dt = _coerce_cutoff(start, end_of_day=False, name="start") if start is not None else None

    out: list[Observation] = []
    for obs in observations:
        elig = validate_temporal_eligibility(obs, as_of=as_of, knowledge_source=k_src)
        if elig.is_uncertain:
            if m_pol is MissingTimestampPolicy.ERROR:
                raise ValueError(elig.reason)
            continue
        if not elig.is_eligible:
            continue
        if start_dt is not None and elig.knowledge_timestamp is not None and elig.knowledge_timestamp < start_dt:
            continue
        out.append(obs)
    return tuple(out)
