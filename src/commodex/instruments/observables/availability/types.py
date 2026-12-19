"""Core immutable types and vocabularies for observation availability (Section 36)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..history.temporal import KnowledgeTimeSource, extract_timestamps
from ..types import Observation

__all__ = (
    "AvailabilityStatus",
    "AccessStatus",
    "StalenessContext",
    "AvailabilityRecord",
    "record_from_observation",
)


class AvailabilityStatus(StrEnum):
    """Canonical availability classifications covering all Section 36.1 concepts."""

    AVAILABLE = "available"
    DELAYED = "delayed"
    PENDING = "pending"
    MISSING = "missing"
    WITHHELD = "withheld"
    UNCERTAIN = "uncertain"


class AccessStatus(StrEnum):
    """Access/entitlement status distinguishing inaccessible/withheld observations from missing ones."""

    ACCESSIBLE = "accessible"
    PENDING = "pending"
    MISSING = "missing"
    WITHHELD = "withheld"
    RESTRICTED = "restricted"
    EMBARGOED = "embargoed"
    UNCERTAIN = "uncertain"


class StalenessContext(StrEnum):
    """Evaluation context governing whether observation age constitutes staleness (Section 36.1).

    A historical settlement price may remain completely valid for a contractual
    fixing even though it would be stale for current market valuation.
    """

    MARKET_VALUATION = "market_valuation"
    CONTRACTUAL_FIXING = "contractual_fixing"
    SETTLEMENT = "settlement"
    RISK_REPORTING = "risk_reporting"
    HISTORICAL_ANALYSIS = "historical_analysis"
    OPERATIONAL_DISPATCH = "operational_dispatch"
    CUSTOM = "custom"


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _non_negative_timedelta(value: timedelta, name: str) -> timedelta:
    if not isinstance(value, timedelta):
        raise TypeError(f"{name} must be a timedelta")
    if value < timedelta(0):
        raise ValueError(f"{name} must be non-negative")
    return value


def _timedelta_to_seconds_decimal(delta: timedelta) -> Decimal:
    total_us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return Decimal(total_us) / Decimal(1_000_000)


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityRecord:
    """Immutable availability metadata for a single expected or observed item.

    All timestamps must be timezone-aware UTC (validated via :class:`UTCTimestamp`).
    Missing timestamps remain ``None`` and are never fabricated.
    """

    observation_id: str | None = None
    requirement_id: str | None = None
    observable_reference: str
    reference_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    received_at: datetime | None = None
    recorded_at: datetime | None = None
    expected_available_at: datetime | None = None
    access_status: AccessStatus | str = AccessStatus.ACCESSIBLE
    access_restriction_reason: str | None = None
    is_forecast: bool = False
    forecast_issued_at: datetime | None = None
    forecast_target_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _opt_text(self.observation_id, "observation_id"))
        object.__setattr__(self, "requirement_id", _opt_text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "reference_date", _opt_date(self.reference_date, "reference_date"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "available_at", _opt_utc(self.available_at, "available_at"))
        object.__setattr__(self, "received_at", _opt_utc(self.received_at, "received_at"))
        object.__setattr__(self, "recorded_at", _opt_utc(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "expected_available_at", _opt_utc(self.expected_available_at, "expected_available_at"))
        acc = (
            self.access_status
            if isinstance(self.access_status, AccessStatus)
            else AccessStatus(str(self.access_status))
        )
        object.__setattr__(self, "access_status", acc)
        object.__setattr__(
            self,
            "access_restriction_reason",
            _opt_text(self.access_restriction_reason, "access_restriction_reason"),
        )
        if not isinstance(self.is_forecast, bool):
            raise TypeError("is_forecast must be a bool")
        object.__setattr__(self, "forecast_issued_at", _opt_utc(self.forecast_issued_at, "forecast_issued_at"))
        object.__setattr__(self, "forecast_target_at", _opt_utc(self.forecast_target_at, "forecast_target_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def item_id(self) -> str:
        return self.observation_id or self.requirement_id or self.observable_reference

    def knowledge_timestamp(self, source: KnowledgeTimeSource = KnowledgeTimeSource.AVAILABLE_AT) -> datetime | None:
        """Return the raw knowledge timestamp for ``source`` without fabricating one if absent."""
        if source is KnowledgeTimeSource.AVAILABLE_AT:
            return self.available_at
        if source is KnowledgeTimeSource.PUBLISHED_AT:
            return self.published_at
        if source is KnowledgeTimeSource.RECEIVED_AT:
            return self.received_at
        if source is KnowledgeTimeSource.RECORDED_AT:
            return self.recorded_at
        # BEST_KNOWN: prefer available_at, then published_at, then received_at, then recorded_at
        for ts in (self.available_at, self.published_at, self.received_at, self.recorded_at):
            if ts is not None:
                return ts
        return None


def record_from_observation(
    observation: Observation,
    *,
    expected_available_at: datetime | UTCTimestamp | None = None,
    access_status: AccessStatus = AccessStatus.ACCESSIBLE,
    requirement_id: str | None = None,
) -> AvailabilityRecord:
    """Project an :class:`Observation` onto an :class:`AvailabilityRecord` without fabricating timestamps."""
    if not isinstance(observation, Observation):
        raise TypeError("observation must be an Observation")
    ts = extract_timestamps(observation)
    return AvailabilityRecord(
        observation_id=str(observation.observation_id),
        requirement_id=requirement_id,
        observable_reference=str(observation.observable_id),
        reference_date=ts.reference_date,
        observed_at=ts.observed_at,
        published_at=ts.published_at,
        available_at=ts.available_at,
        received_at=ts.received_at,
        recorded_at=ts.recorded_at,
        expected_available_at=expected_available_at,
        access_status=access_status,
    )
