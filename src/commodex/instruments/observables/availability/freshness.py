"""Observation age and freshness measurement relative to explicit evaluation time (Section 36.1 & 36.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ..history.temporal import KnowledgeTimeSource
from ..types import Observation
from .types import (
    AvailabilityRecord,
    _req_utc,
    _timedelta_to_seconds_decimal,
    record_from_observation,
)

__all__ = (
    "AgeReferenceBasis",
    "FreshnessMeasurement",
    "get_observation_age",
    "measure_freshness",
)


class AgeReferenceBasis(StrEnum):
    """Which observation timestamp serves as the age anchor for freshness evaluation."""

    OBSERVED_AT = "observed_at"
    PUBLISHED_AT = "published_at"
    AVAILABLE_AT = "available_at"
    RECEIVED_AT = "received_at"
    RECORDED_AT = "recorded_at"
    BEST_KNOWN = "best_known"


@dataclass(frozen=True, slots=True, kw_only=True)
class FreshnessMeasurement:
    """Explicit age measurement relative to ``as_of``."""

    item_id: str
    as_of: datetime
    anchor_timestamp: datetime | None
    anchor_basis: AgeReferenceBasis
    age: timedelta | None
    age_seconds: Decimal | None
    age_hours: Decimal | None
    is_future_relative_to_as_of: bool


def _resolve_anchor(rec: AvailabilityRecord, basis: AgeReferenceBasis) -> datetime | None:
    if basis is AgeReferenceBasis.OBSERVED_AT:
        return rec.observed_at
    if basis is AgeReferenceBasis.PUBLISHED_AT:
        return rec.published_at
    if basis is AgeReferenceBasis.AVAILABLE_AT:
        return rec.available_at
    if basis is AgeReferenceBasis.RECEIVED_AT:
        return rec.received_at
    if basis is AgeReferenceBasis.RECORDED_AT:
        return rec.recorded_at
    return rec.knowledge_timestamp(KnowledgeTimeSource.BEST_KNOWN) or rec.observed_at


def measure_freshness(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp,
    basis: AgeReferenceBasis | str = AgeReferenceBasis.AVAILABLE_AT,
) -> FreshnessMeasurement:
    """Compute exact observation age relative to explicit UTC ``as_of`` (never system clock)."""
    eval_ts = _req_utc(as_of, "as_of")
    rec = record_from_observation(subject) if isinstance(subject, Observation) else subject
    if not isinstance(rec, AvailabilityRecord):
        raise TypeError("subject must be an AvailabilityRecord or Observation")
    b = basis if isinstance(basis, AgeReferenceBasis) else AgeReferenceBasis(str(basis))
    anchor = _resolve_anchor(rec, b)

    if anchor is None:
        return FreshnessMeasurement(
            item_id=rec.item_id,
            as_of=eval_ts,
            anchor_timestamp=None,
            anchor_basis=b,
            age=None,
            age_seconds=None,
            age_hours=None,
            is_future_relative_to_as_of=False,
        )

    age = eval_ts - anchor
    secs = _timedelta_to_seconds_decimal(age)
    return FreshnessMeasurement(
        item_id=rec.item_id,
        as_of=eval_ts,
        anchor_timestamp=anchor,
        anchor_basis=b,
        age=age,
        age_seconds=secs,
        age_hours=secs / Decimal("3600"),
        is_future_relative_to_as_of=age < timedelta(0),
    )


def get_observation_age(
    subject: AvailabilityRecord | Observation,
    *,
    as_of: datetime | UTCTimestamp,
    basis: AgeReferenceBasis | str = AgeReferenceBasis.AVAILABLE_AT,
) -> timedelta | None:
    """Return the elapsed age of ``subject`` at explicit evaluation timestamp ``as_of`` (Section 36.2).

    Returns ``None`` if the requested anchor timestamp is absent (never fabricates a timestamp).
    Raises ``ValueError`` if the anchor timestamp lies strictly after ``as_of``.
    """
    m = measure_freshness(subject, as_of=as_of, basis=basis)
    if m.is_future_relative_to_as_of:
        raise ValueError(
            f"Observation {m.item_id!r} has {m.anchor_basis.value} strictly after as_of "
            f"({m.anchor_timestamp!r} > {m.as_of!r})"
        )
    return m.age
