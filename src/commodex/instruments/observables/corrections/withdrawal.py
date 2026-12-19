"""Append-only observation withdrawal preserving original history (Section 37.2 & 37.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from .revision import get_latest_observation
from .types import RevisionKind, RevisionRecord, _req_utc

__all__ = (
    "WithdrawalRecord",
    "withdraw_observation",
    "is_withdrawn",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WithdrawalRecord:
    """Immutable audit record documenting withdrawal of a previously published observation."""

    withdrawn_observation_id: str
    withdrawal_entry: RevisionRecord
    withdrawn_at: datetime
    reason: str


def withdraw_observation(
    prior: RevisionRecord,
    *,
    withdrawal_observation_id: str,
    withdrawn_at: datetime | UTCTimestamp,
    reason: str,
    available_at: datetime | UTCTimestamp | None = None,
    source_reference: str | None = None,
    idempotency_key: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> WithdrawalRecord:
    """Create an append-only withdrawal record superseding ``prior`` (Section 37.2).

    Never deletes ``prior`` from history; records an explicit ``WITHDRAWAL``
    entry so point-in-time queries before ``withdrawn_at`` remain reproducible.
    """
    if not isinstance(prior, RevisionRecord):
        raise TypeError("prior must be a RevisionRecord")
    ts = _req_utc(withdrawn_at, "withdrawn_at")
    why = _text(reason, "reason")

    merged_meta = dict(prior.metadata)
    if metadata:
        merged_meta.update(metadata)
    merged_meta["withdrawn_observation_id"] = prior.observation_id

    entry = RevisionRecord(
        observation_id=withdrawal_observation_id,
        observable_reference=prior.observable_reference,
        series_key=prior.series_key,
        revision_number=prior.revision_number + 1,
        revision_kind=RevisionKind.WITHDRAWAL,
        value=None,
        unit=prior.unit,
        currency=prior.currency,
        status=ObservationStatus.WITHDRAWN,
        observed_at=prior.observed_at,
        published_at=ts,
        available_at=available_at if available_at is not None else ts,
        supersedes_observation_id=prior.observation_id,
        settlement_run=prior.settlement_run,
        reason=why,
        source_reference=source_reference or prior.source_reference,
        idempotency_key=idempotency_key,
        metadata=merged_meta,
    )
    return WithdrawalRecord(
        withdrawn_observation_id=prior.observation_id,
        withdrawal_entry=entry,
        withdrawn_at=ts,
        reason=why,
    )


def is_withdrawn(
    records: Sequence[RevisionRecord],
    *,
    as_of: datetime | UTCTimestamp | None = None,
) -> bool:
    """Return True if the latest revision as of ``as_of`` is an active withdrawal."""
    latest = get_latest_observation(records, as_of=as_of, include_withdrawn=True)
    return latest is not None and latest.is_withdrawal
