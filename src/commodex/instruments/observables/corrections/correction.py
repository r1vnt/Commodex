"""Observation correction construction preserving original values and independent timestamps (Section 37)."""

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
    "CorrectionRecord",
    "create_correction",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CorrectionRecord:
    """Immutable audit link between a prior observation and its corrected revision."""

    prior_record: RevisionRecord
    corrected_record: RevisionRecord
    value_delta: Decimal | None
    correction_reason: str
    corrected_at: datetime


def create_correction(
    prior: RevisionRecord,
    *,
    new_observation_id: str,
    new_value: Decimal | int | str,
    published_at: datetime | UTCTimestamp,
    reason: str,
    available_at: datetime | UTCTimestamp | None = None,
    status: ObservationStatus | str = ObservationStatus.CORRECTED,
    settlement_run: str | None = None,
    source_reference: str | None = None,
    idempotency_key: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> CorrectionRecord:
    """Issue a corrected :class:`RevisionRecord` superseding ``prior`` without altering ``prior``."""
    if not isinstance(prior, RevisionRecord):
        raise TypeError("prior must be a RevisionRecord")
    val = _exact_decimal_opt(new_value, "new_value")
    assert val is not None
    pub = _req_utc(published_at, "published_at")
    why = _text(reason, "reason")

    merged_meta = dict(prior.metadata)
    if metadata:
        merged_meta.update(metadata)
    merged_meta["prior_observation_id"] = prior.observation_id

    corrected = RevisionRecord(
        observation_id=new_observation_id,
        observable_reference=prior.observable_reference,
        series_key=prior.series_key,
        revision_number=prior.revision_number + 1,
        revision_kind=RevisionKind.CORRECTION,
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
    return CorrectionRecord(
        prior_record=prior,
        corrected_record=corrected,
        value_delta=delta,
        correction_reason=why,
        corrected_at=pub,
    )
