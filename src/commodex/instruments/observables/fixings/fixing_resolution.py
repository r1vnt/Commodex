"""Point-in-time fixing resolution engine (Section 30.4)."""

from __future__ import annotations

from collections.abc import Sequence

from ..enums import ObservationStatus
from .base import FixingProviderProtocol
from .enums import (
    FixingClassification,
    FixingRejectionReason,
    PreliminaryAcceptancePolicy,
)
from .fixing_record import FixingRecord
from .fixing_requirement import FixingRequirement
from .fixing_series import FixingSeries, RejectedCandidate, ResolvedFixingEntry
from .types import FixingResolutionContext

__all__ = (
    "resolve_fixing",
    "resolve_fixing_series",
)


def _is_requirement_due(req: FixingRequirement, ctx: FixingResolutionContext) -> bool:
    key = req.observation_key
    if ctx.as_of_datetime is not None:
        if req.expected_available_at is not None:
            return req.expected_available_at <= ctx.as_of_datetime
        if key.instant is not None:
            return key.instant <= ctx.as_of_datetime
        if key.window is not None:
            return key.window.end <= ctx.as_of_datetime
        assert key.observation_date is not None
        return key.observation_date <= ctx.as_of_date
    # Civil date cutoff
    if key.observation_date is not None:
        return key.observation_date <= ctx.as_of_date
    if key.instant is not None:
        return key.instant.date() <= ctx.as_of_date
    assert key.window is not None
    return key.window.end.date() <= ctx.as_of_date


def _is_record_available_as_of(rec: FixingRecord, ctx: FixingResolutionContext) -> bool:
    if not ctx.require_published_before_as_of:
        return True
    avail_ts = rec.available_at or rec.published_at
    if avail_ts is None:
        return True
    if ctx.as_of_datetime is not None:
        return avail_ts <= ctx.as_of_datetime
    return avail_ts.date() <= ctx.as_of_date


def _evaluate_candidate(
    req: FixingRequirement,
    rec: FixingRecord,
    ctx: FixingResolutionContext,
) -> RejectedCandidate | None:
    if rec.observable_reference != req.observable_reference:
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.OBSERVABLE_MISMATCH,
            detail=f"Observable {rec.observable_reference!r} != {req.observable_reference!r}",
        )
    if rec.status is ObservationStatus.WITHDRAWN:
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.WITHDRAWN,
            detail=f"Fixing {rec.fixing_id!r} was withdrawn",
        )
    if not _is_record_available_as_of(rec, ctx):
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.NOT_YET_AVAILABLE_AS_OF,
            detail=f"Fixing {rec.fixing_id!r} not yet published/available as of {ctx.as_of}",
        )
    if req.required_unit is not None and rec.unit.strip().lower() != req.required_unit.strip().lower():
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.UNIT_MISMATCH,
            detail=f"Unit {rec.unit!r} != required {req.required_unit!r}",
        )
    if req.required_currency is not None and (rec.currency is None or rec.currency != req.required_currency):
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.CURRENCY_MISMATCH,
            detail=f"Currency {rec.currency!r} != required {req.required_currency!r}",
        )
    allowed_sources = req.allowed_sources or ctx.allowed_sources
    if allowed_sources and (rec.source_reference is None or rec.source_reference not in allowed_sources):
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.SOURCE_UNAUTHORIZED,
            detail=f"Source {rec.source_reference!r} not in allowed sources {allowed_sources!r}",
        )
    if rec.is_substituted and not ctx.allow_substituted:
        return RejectedCandidate(
            record=rec,
            reason=FixingRejectionReason.SOURCE_UNAUTHORIZED,
            detail="Substituted fixings are disallowed by context",
        )
    if rec.is_preliminary:
        if ctx.preliminary_policy is PreliminaryAcceptancePolicy.REJECT_PRELIMINARY or not req.is_provisional_allowed:
            return RejectedCandidate(
                record=rec,
                reason=FixingRejectionReason.PRELIMINARY_NOT_PERMITTED,
                detail="Preliminary fixing rejected under contractual policy",
            )
    return None


def _select_best_accepted(candidates: Sequence[FixingRecord]) -> FixingRecord:
    """Choose the authoritative accepted fixing: final/corrected over preliminary, then highest revision."""
    def _rank(rec: FixingRecord) -> tuple[int, int, int]:
        finality = 2 if rec.is_final else 1
        corrected = 1 if rec.classification is FixingClassification.CORRECTED else 0
        return (finality, corrected, rec.revision)

    return max(candidates, key=_rank)


def resolve_fixing(
    requirement: FixingRequirement,
    candidates: Sequence[FixingRecord],
    *,
    context: FixingResolutionContext,
) -> ResolvedFixingEntry:
    """Resolve a single :class:`FixingRequirement` against supplied provider records as of ``context.as_of``."""
    if not isinstance(requirement, FixingRequirement):
        raise TypeError("requirement must be a FixingRequirement")
    if not isinstance(context, FixingResolutionContext):
        raise TypeError("context must be a FixingResolutionContext")

    matching = tuple(c for c in candidates if c.observation_key == requirement.observation_key)
    accepted: list[FixingRecord] = []
    rejected: list[RejectedCandidate] = []

    for rec in matching:
        rej = _evaluate_candidate(requirement, rec, context)
        if rej is None:
            accepted.append(rec)
        else:
            rejected.append(rej)

    if accepted:
        winner = _select_best_accepted(accepted)
        if winner.classification is FixingClassification.CORRECTED:
            cls = FixingClassification.CORRECTED
        elif winner.is_substituted or winner.classification is FixingClassification.SUBSTITUTED:
            cls = FixingClassification.SUBSTITUTED
        elif winner.is_preliminary:
            cls = FixingClassification.PRELIMINARY
        elif winner.is_final:
            cls = FixingClassification.FINAL
        else:
            cls = FixingClassification.ACCEPTED
        return ResolvedFixingEntry(
            requirement=requirement,
            classification=cls,
            accepted_record=winner,
            available_records=matching,
            rejected_candidates=tuple(rejected),
        )

    is_due = _is_requirement_due(requirement, context)
    if not is_due:
        cls = FixingClassification.PENDING
    elif rejected:
        # Distinguish candidates filtered solely due to not-yet-available vs genuine contractual rejection
        non_future_rej = [r for r in rejected if r.reason is not FixingRejectionReason.NOT_YET_AVAILABLE_AS_OF]
        cls = FixingClassification.REJECTED if non_future_rej else FixingClassification.MISSING
    else:
        cls = FixingClassification.MISSING

    return ResolvedFixingEntry(
        requirement=requirement,
        classification=cls,
        accepted_record=None,
        available_records=matching,
        rejected_candidates=tuple(rejected),
    )


def resolve_fixing_series(
    series_id: str,
    requirements: Sequence[FixingRequirement],
    *,
    context: FixingResolutionContext,
    records: Sequence[FixingRecord] = (),
    provider: FixingProviderProtocol | None = None,
) -> FixingSeries:
    """Resolve a full sequence of :class:`FixingRequirement` items against records and/or an external provider."""
    reqs = tuple(requirements)
    if not reqs:
        raise ValueError("requirements cannot be empty")
    if not isinstance(context, FixingResolutionContext):
        raise TypeError("context must be a FixingResolutionContext")

    all_records: list[FixingRecord] = list(records)
    if provider is not None:
        if not isinstance(provider, FixingProviderProtocol):
            raise TypeError("provider must satisfy FixingProviderProtocol")
        seen_obs = set()
        for r in reqs:
            if r.observable_reference not in seen_obs:
                seen_obs.add(r.observable_reference)
                all_records.extend(provider.get_fixings(r.observable_reference))

    entries = tuple(
        resolve_fixing(req, all_records, context=context)
        for req in reqs
    )
    return FixingSeries(
        series_id=series_id,
        observable_reference=reqs[0].observable_reference,
        as_of=context.as_of,
        entries=entries,
    )
