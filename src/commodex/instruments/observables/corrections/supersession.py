"""Explicit supersession relationships across observation revisions (Section 37.2 & 37.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from .types import RevisionKind, RevisionRecord, _req_utc

__all__ = (
    "SupersessionLink",
    "supersede_observation",
    "is_superseded",
    "get_supersession_links",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SupersessionLink:
    """Explicit directed link stating that ``superseding_observation_id`` supersedes ``superseded_observation_id``."""

    superseded_observation_id: str
    superseding_observation_id: str
    superseded_at: datetime
    reason: str | None = None


def supersede_observation(
    prior: RevisionRecord,
    *,
    new_observation_id: str,
    new_value: Decimal | int | str,
    published_at: datetime | UTCTimestamp,
    reason: str,
    available_at: datetime | UTCTimestamp | None = None,
    status: ObservationStatus | str = ObservationStatus.FINAL,
    revision_kind: RevisionKind | str = RevisionKind.SUPERSESSION,
    settlement_run: str | None = None,
    source_reference: str | None = None,
    idempotency_key: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> RevisionRecord:
    """Create a new :class:`RevisionRecord` explicitly superseding ``prior`` (Section 37.2)."""
    if not isinstance(prior, RevisionRecord):
        raise TypeError("prior must be a RevisionRecord")
    pub = _req_utc(published_at, "published_at")
    why = _text(reason, "reason")

    merged_meta = dict(prior.metadata)
    if metadata:
        merged_meta.update(metadata)

    return RevisionRecord(
        observation_id=new_observation_id,
        observable_reference=prior.observable_reference,
        series_key=prior.series_key,
        revision_number=prior.revision_number + 1,
        revision_kind=revision_kind,
        value=new_value,
        unit=prior.unit,
        currency=prior.currency,
        status=status,
        observed_at=prior.observed_at,
        published_at=pub,
        available_at=available_at if available_at is not None else pub,
        supersedes_observation_id=prior.observation_id,
        settlement_run=settlement_run or prior.settlement_run,
        reason=why,
        source_reference=source_reference or prior.source_reference,
        idempotency_key=idempotency_key,
        metadata=merged_meta,
    )


def get_supersession_links(records: Sequence[RevisionRecord]) -> tuple[SupersessionLink, ...]:
    """Extract all explicit :class:`SupersessionLink` relationships from ``records``."""
    return tuple(
        SupersessionLink(
            superseded_observation_id=r.supersedes_observation_id,
            superseding_observation_id=r.observation_id,
            superseded_at=r.published_at,
            reason=r.reason,
        )
        for r in records
        if r.supersedes_observation_id is not None
    )


def is_superseded(
    observation_id: str,
    records: Sequence[RevisionRecord],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> bool:
    """Return True if ``observation_id`` has been superseded by another revision (on or before ``as_of`` if supplied)."""
    target = _text(observation_id, "observation_id")
    cutoff = _req_utc(as_of, "as_of") if as_of is not None else None
    return any(
        r.supersedes_observation_id == target and (cutoff is None or r.knowledge_time <= cutoff)
        for r in records
    )
