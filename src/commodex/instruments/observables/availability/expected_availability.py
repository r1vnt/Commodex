"""Expected availability schedule and scheduled publication time queries (Section 36.1 & 36.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ....core.calendar.types import UTCTimestamp
from .publication_lag import PublicationLagSpec, compute_expected_publication_time
from .types import AvailabilityRecord, _non_negative_timedelta, _req_utc

__all__ = (
    "ExpectedAvailability",
    "get_expected_publication_time",
    "is_expected",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpectedAvailability:
    """Scheduled publication expectation for an observable item."""

    observable_reference: str
    expected_publication_time: datetime
    grace_period: timedelta = timedelta(0)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "expected_publication_time",
            _req_utc(self.expected_publication_time, "expected_publication_time"),
        )
        object.__setattr__(self, "grace_period", _non_negative_timedelta(self.grace_period, "grace_period"))

    @property
    def overdue_after(self) -> datetime:
        return self.expected_publication_time + self.grace_period


def get_expected_publication_time(
    subject: AvailabilityRecord | ExpectedAvailability | date | datetime | UTCTimestamp,
    *,
    lag: PublicationLagSpec | None = None,
) -> datetime | None:
    """Return the expected UTC publication timestamp for ``subject`` (Section 36.2).

    Never fabricates a timestamp if neither ``expected_available_at`` nor a
    ``PublicationLagSpec`` is provided.
    """
    if isinstance(subject, ExpectedAvailability):
        return subject.expected_publication_time

    if isinstance(subject, AvailabilityRecord):
        if subject.expected_available_at is not None:
            return subject.expected_available_at
        if lag is not None:
            ref: date | datetime | None = subject.observed_at or subject.reference_date
            if ref is not None:
                return compute_expected_publication_time(ref, lag)
        return None

    if lag is None:
        raise ValueError("lag (PublicationLagSpec) is required when computing from a raw date/datetime reference")
    return compute_expected_publication_time(subject, lag)


def is_expected(
    subject: AvailabilityRecord | ExpectedAvailability,
    *,
    as_of: datetime | UTCTimestamp,
    lag: PublicationLagSpec | None = None,
) -> bool:
    """Return True if the observation is expected to be published on or before ``as_of`` (Section 36.2).

    Returns ``False`` when ``as_of`` precedes the expected publication time
    (i.e. the observation is still pending) or when no expected publication time
    is defined.
    """
    eval_ts = _req_utc(as_of, "as_of")
    expected_at = get_expected_publication_time(subject, lag=lag)
    if expected_at is None:
        return False
    return eval_ts >= expected_at
