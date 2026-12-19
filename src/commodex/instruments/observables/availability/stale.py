"""Context-specific observation staleness policies and evaluation (Section 36.1 & 36.2).

Staleness is strictly context-specific: a historical settlement price may remain
entirely valid (not stale) for a contractual fixing even though the exact same
observation would be stale for current market valuation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from ..types import Observation
from .freshness import AgeReferenceBasis, FreshnessMeasurement, measure_freshness
from .types import (
    AvailabilityRecord,
    StalenessContext,
    _non_negative_timedelta,
    _req_utc,
)

__all__ = (
    "StalenessPolicy",
    "StalenessAssessment",
    "assess_staleness",
    "is_stale",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StalenessPolicy:
    """Context-specific tolerance defining when an observation becomes stale.

    When ``max_age`` is ``None`` (typical for ``CONTRACTUAL_FIXING``,
    ``SETTLEMENT``, or ``HISTORICAL_ANALYSIS``), historical observations are
    never flagged stale purely due to elapsed age.
    """

    context: StalenessContext | str
    max_age: timedelta | None = None
    basis: AgeReferenceBasis | str = AgeReferenceBasis.AVAILABLE_AT
    treat_missing_timestamp_as_stale: bool = True

    def __post_init__(self) -> None:
        ctx = self.context if isinstance(self.context, StalenessContext) else StalenessContext(str(self.context))
        object.__setattr__(self, "context", ctx)
        if self.max_age is not None:
            object.__setattr__(self, "max_age", _non_negative_timedelta(self.max_age, "max_age"))
        b = self.basis if isinstance(self.basis, AgeReferenceBasis) else AgeReferenceBasis(str(self.basis))
        object.__setattr__(self, "basis", b)
        if not isinstance(self.treat_missing_timestamp_as_stale, bool):
            raise TypeError("treat_missing_timestamp_as_stale must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class StalenessAssessment:
    """Structured outcome of evaluating observation staleness under a context-specific policy."""

    item_id: str
    context: StalenessContext
    as_of: datetime
    freshness: FreshnessMeasurement
    max_age: timedelta | None
    is_stale: bool
    is_uncertain: bool
    reason: str


def assess_staleness(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp,
    policy: StalenessPolicy,
) -> StalenessAssessment:
    """Evaluate staleness of ``subject`` at explicit ``as_of`` under context-specific ``policy``."""
    if not isinstance(policy, StalenessPolicy):
        raise TypeError("policy must be a StalenessPolicy")
    eval_ts = _req_utc(as_of, "as_of")
    fresh = measure_freshness(subject, as_of=eval_ts, basis=policy.basis)

    if fresh.is_future_relative_to_as_of:
        return StalenessAssessment(
            item_id=fresh.item_id,
            context=policy.context,
            as_of=eval_ts,
            freshness=fresh,
            max_age=policy.max_age,
            is_stale=False,
            is_uncertain=True,
            reason="Observation timestamp lies after as_of; not yet available at evaluation time",
        )

    if policy.max_age is None:
        return StalenessAssessment(
            item_id=fresh.item_id,
            context=policy.context,
            as_of=eval_ts,
            freshness=fresh,
            max_age=None,
            is_stale=False,
            is_uncertain=fresh.anchor_timestamp is None,
            reason=f"No age expiration applies under {policy.context.value} context",
        )

    if fresh.age is None:
        return StalenessAssessment(
            item_id=fresh.item_id,
            context=policy.context,
            as_of=eval_ts,
            freshness=fresh,
            max_age=policy.max_age,
            is_stale=policy.treat_missing_timestamp_as_stale,
            is_uncertain=True,
            reason=f"Anchor timestamp ({policy.basis.value}) missing; cannot verify freshness",
        )

    if fresh.age > policy.max_age:
        return StalenessAssessment(
            item_id=fresh.item_id,
            context=policy.context,
            as_of=eval_ts,
            freshness=fresh,
            max_age=policy.max_age,
            is_stale=True,
            is_uncertain=False,
            reason=(
                f"Observation age ({fresh.age}) exceeds {policy.context.value} "
                f"tolerance ({policy.max_age})"
            ),
        )

    return StalenessAssessment(
        item_id=fresh.item_id,
        context=policy.context,
        as_of=eval_ts,
        freshness=fresh,
        max_age=policy.max_age,
        is_stale=False,
        is_uncertain=False,
        reason=f"Observation is fresh within {policy.context.value} tolerance ({policy.max_age})",
    )


def is_stale(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp,
    policy: StalenessPolicy,
) -> bool:
    """Return True if ``subject`` is stale at ``as_of`` under context-specific ``policy`` (Section 36.2)."""
    return assess_staleness(subject, as_of=as_of, policy=policy).is_stale
