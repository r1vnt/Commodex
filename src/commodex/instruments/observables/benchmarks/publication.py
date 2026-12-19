"""Benchmark publication tracking and delay detection (Section 9.2)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .enums import PublicationStatus
from .types import PublicationRecord

__all__ = (
    "PublicationRecord",
    "record_publication",
    "is_publication_delayed",
    "publication_delay",
    "is_published_as_of",
)


def _utc(value: datetime | UTCTimestamp) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError("as_of must be a timezone-aware datetime or UTCTimestamp")


def record_publication(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    status: PublicationStatus | str = PublicationStatus.PUBLISHED,
    publication_calendar: str | None = None,
    expected_publication_time: datetime | None = None,
    actual_publication_time: datetime | None = None,
    notes: str = "",
) -> PublicationRecord:
    """Create an immutable :class:`PublicationRecord` for a benchmark release."""
    return PublicationRecord(
        benchmark_id=benchmark_id,
        reference_date=reference_date,
        status=status,
        publication_calendar=publication_calendar,
        expected_publication_time=expected_publication_time,
        actual_publication_time=actual_publication_time,
        notes=notes,
    )


def publication_delay(record: PublicationRecord, *, as_of: datetime | UTCTimestamp | None = None) -> timedelta | None:
    """Return observed publication delay, or elapsed delay at explicit ``as_of`` if still unpublished."""
    if not isinstance(record, PublicationRecord):
        raise TypeError("record must be a PublicationRecord")
    if record.delay_duration is not None:
        return record.delay_duration
    if record.expected_publication_time is not None and as_of is not None:
        as_of_utc = _utc(as_of)
        delta = as_of_utc - record.expected_publication_time
        return delta if delta > timedelta(0) else timedelta(0)
    return None


def is_publication_delayed(
    record: PublicationRecord,
    *,
    as_of: datetime | UTCTimestamp | None = None,
    grace_period: timedelta = timedelta(0),
) -> bool:
    """Return ``True`` if the publication is explicitly DELAYED or exceeded expected time + ``grace_period``."""
    if not isinstance(record, PublicationRecord):
        raise TypeError("record must be a PublicationRecord")
    if not isinstance(grace_period, timedelta) or grace_period < timedelta(0):
        raise ValueError("grace_period must be a non-negative timedelta")
    if record.status is PublicationStatus.DELAYED:
        return True
    delay = publication_delay(record, as_of=as_of)
    return delay is not None and delay > grace_period


def is_published_as_of(record: PublicationRecord, *, as_of: datetime | UTCTimestamp) -> bool:
    """Return ``True`` if the benchmark publication was released on or before ``as_of``."""
    if not isinstance(record, PublicationRecord):
        raise TypeError("record must be a PublicationRecord")
    if record.status not in {
        PublicationStatus.PUBLISHED,
        PublicationStatus.CORRECTED,
        PublicationStatus.RESTATED,
    }:
        return False
    if record.actual_publication_time is None:
        return False
    return record.actual_publication_time <= _utc(as_of)
