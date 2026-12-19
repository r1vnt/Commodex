"""Formal observation restatement (official benchmark, assay, or agency restatement) (Section 37)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus
from .types import RevisionKind, RevisionRecord, _exact_decimal_opt, _req_utc

__all__ = (
    "RestatementRecord",
    "create_restatement",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RestatementRecord:
    """Immutable record of a formal administrator, metering, or assay restatement."""

    prior_record: RevisionRecord
    restated_record: RevisionRecord
    restatement_scope: str
    reason: str
    value_delta: Decimal | None
    restated_at: datetime


def create_restatement(
    prior: RevisionRecord,
    *,
    new_observation_id: str,
    new_value: Decimal | int | str,
    published_at: datetime | UTCTimestamp,
    restatement_scope: str,
    reason: str,
    available_at: datetime | UTCTimestamp | None = None,
    status: ObservationStatus | str = ObservationStatus.CORRECTED,
    settlement_run: str | None = None,
    source_reference: str | None = None,
    idempotency_key: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> RestatementRecord:
    """Issue a formal ``RESTATEMENT`` revision superseding ``prior`` while preserving full lineage."""
    if not isinstance(prior, RevisionRecord):
        raise TypeError("prior must be a RevisionRecord")
    val = _exact_decimal_opt(new_value, "new_value")
    assert val is not None
    pub = _req_utc(published_at, "published_at")
    scope = _text(restatement_scope, "restatement_scope")
    why = _text(reason, "reason")

    merged_meta = dict(prior.metadata)
    if metadata:
        merged_meta.update(metadata)
    merged_meta["restatement_scope"] = scope

    restated = RevisionRecord(
        observation_id=new_observation_id,
        observable_reference=prior.observable_reference,
        series_key=prior.series_key,
        revision_number=prior.revision_number + 1,
        revision_kind=RevisionKind.RESTATEMENT,
        value=val,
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
    delta = (val - prior.value) if prior.value is not None else None
    return RestatementRecord(
        prior_record=prior,
        restated_record=restated,
        restatement_scope=scope,
        reason=why,
        value_delta=delta,
        restated_at=pub,
    )
