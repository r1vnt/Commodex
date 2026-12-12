"""Structural Protocol interfaces for Commodex calendar capabilities and extensions.

All 18 protocols are ``@runtime_checkable`` so user-defined calendars, external adapters,
stores, caches, clocks, and reference-data providers integrate via structural subtyping
without inheriting from rigid framework base classes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol, runtime_checkable

from commodex.core.calendar.enums import (
    BusinessDayConvention,
    CalculationPolicy,
    CalendarType,
    SessionState,
)
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarSnapshot,
    CalendarVersion,
    ContractTenor,
    DateRange,
    DeliveryDate,
    DeliveryPeriod,
    FixingDate,
    Holiday,
    LocalTimestamp,
    PricingPeriod,
    SettlementDate,
    TimeInterval,
    TradeDate,
    TradingSession,
    UTCTimestamp,
    YearMonth,
)

# ---------------------------------------------------------------------------
# 1. Core & Domain Calendar Protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class CalendarProtocol(Protocol):
    """Common structural interface shared by all Commodex calendar implementations."""

    @property
    def calendar_id(self) -> str:
        """Canonical unique identifier for this calendar."""
        ...

    @property
    def calendar_type(self) -> CalendarType:
        """Functional domain classification of this calendar."""
        ...

    @property
    def timezone(self) -> str:
        """Authoritative IANA timezone name for wall-clock interpretations."""
        ...

    @property
    def version(self) -> str:
        """Calendar rule-set version string."""
        ...

    def supports_date(self, value: date) -> bool:
        """Return ``True`` if ``value`` lies within this calendar's effective validity bounds."""
        ...


@runtime_checkable
class BusinessCalendarProtocol(Protocol):
    """Structural interface for business-day qualification, rolling, and counting."""

    def is_business_day(self, value: date) -> bool:
        """Return ``True`` if ``value`` is an operating business day."""
        ...

    def adjust(
        self,
        value: date,
        convention: BusinessDayConvention,
    ) -> date:
        """Roll ``value`` onto a valid business day according to ``convention``."""
        ...

    def offset(
        self,
        value: date,
        days: int,
    ) -> date:
        """Shift ``value`` by ``days`` signed business days."""
        ...


@runtime_checkable
class TradingCalendarProtocol(Protocol):
    """Structural interface for exchange trading-day, session, and market-state queries."""

    def is_trading_day(self, value: date) -> bool:
        """Return ``True`` if exchange trading occurs for assigned trade date ``value``."""
        ...

    def session_for_date(self, trade_date: date | TradeDate) -> TradingSession | None:
        """Return the ``TradingSession`` for ``trade_date``, or ``None`` if closed."""
        ...

    def trade_date_for_timestamp(self, timestamp: UTCTimestamp) -> TradeDate | None:
        """Map an absolute UTC instant to its assigned exchange ``TradeDate``, if open."""
        ...

    def session_state_at(self, timestamp: UTCTimestamp) -> SessionState:
        """Return the operational ``SessionState`` at ``timestamp``."""
        ...


@runtime_checkable
class DeliveryCalendarProtocol(Protocol):
    """Structural interface for physical commodity delivery windows (gas days, power blocks, laycans)."""

    def is_delivery_day(self, value: date) -> bool:
        """Return ``True`` if physical flow/delivery is permitted on ``value``."""
        ...

    def delivery_interval_for_date(
        self, delivery_date: date | DeliveryDate
    ) -> TimeInterval:
        """Return the exact half-open UTC ``TimeInterval`` for ``delivery_date`` (DST-aware)."""
        ...

    def delivery_period_for_tenor(self, tenor: ContractTenor) -> DeliveryPeriod:
        """Resolve ``tenor`` into a concrete physical ``DeliveryPeriod``."""
        ...


@runtime_checkable
class SettlementCalendarProtocol(Protocol):
    """Structural interface for financial cash, clearing, and margin settlement dates."""

    def is_settlement_day(self, value: date) -> bool:
        """Return ``True`` if financial settlement can clear on ``value``."""
        ...

    def settlement_date(
        self,
        anchor_date: date,
        lag_days: int = 2,
        convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
    ) -> SettlementDate:
        """Compute the ``SettlementDate`` ``lag_days`` settlement days after ``anchor_date``."""
        ...


@runtime_checkable
class PricingCalendarProtocol(Protocol):
    """Structural interface for benchmark price observation and averaging schedules."""

    def is_pricing_day(self, value: date) -> bool:
        """Return ``True`` if benchmark price assessments are published on ``value``."""
        ...

    def fixing_dates_in_range(self, date_range: DateRange) -> tuple[FixingDate, ...]:
        """Return all ordered ``FixingDate`` observations inside half-open ``date_range``."""
        ...

    def pricing_period(
        self,
        date_range: DateRange,
        convention: str = "all_business_days",
    ) -> PricingPeriod:
        """Construct a materialized ``PricingPeriod`` over ``date_range``."""
        ...


# ---------------------------------------------------------------------------
# 2. Component Provider & Rule Evaluation Protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class HolidayProviderProtocol(Protocol):
    """Structural interface for rule-based or table-backed holiday lookup."""

    def is_holiday(self, value: date) -> bool:
        """Return ``True`` if ``value`` is a full-day holiday."""
        ...

    def holiday_on(self, value: date) -> Holiday | None:
        """Return the ``Holiday`` record for ``value`` (including early closes), or ``None``."""
        ...

    def holidays_in_range(self, date_range: DateRange) -> tuple[Holiday, ...]:
        """Return all ``Holiday`` records falling within half-open ``date_range``."""
        ...


@runtime_checkable
class SessionProviderProtocol(Protocol):
    """Structural interface for intraday and overnight trading-session generation."""

    def session_for_trade_date(
        self, trade_date: date | TradeDate
    ) -> TradingSession | None:
        """Return the ``TradingSession`` for ``trade_date``, or ``None`` if non-trading."""
        ...

    def sessions_in_range(self, date_range: DateRange) -> tuple[TradingSession, ...]:
        """Return ordered ``TradingSession`` objects for all trading days in ``date_range``."""
        ...


@runtime_checkable
class DateRuleProtocol(Protocol):
    """Structural interface for evaluating declarative expiry, notice, or fixing date rules."""

    def evaluate(
        self,
        anchor: date | YearMonth | DateRange,
        calendar: BusinessCalendarProtocol | None = None,
    ) -> date:
        """Evaluate this date rule relative to ``anchor`` using ``calendar``."""
        ...


# ---------------------------------------------------------------------------
# 3. Adapter, Persistence, Registry, Override, Cache & Serialisation Protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class CalendarAdapterProtocol(Protocol):
    """Structural interface for external calendar libraries and official exchange feeds."""

    @property
    def source_name(self) -> str:
        """Identifier of the external schedule provider."""
        ...

    def list_external_ids(self) -> tuple[str, ...]:
        """Return external calendar codes supported by this adapter."""
        ...

    def to_calendar_definition(
        self,
        external_id: str,
        *,
        valid_range: DateRange | None = None,
    ) -> CalendarDefinition:
        """Translate ``external_id`` into a canonical Commodex ``CalendarDefinition``."""
        ...


@runtime_checkable
class CalendarStoreProtocol(Protocol):
    """Structural interface for durable storage of versioned ``CalendarDefinition`` records."""

    def save(self, definition: CalendarDefinition) -> None:
        """Persist ``definition`` keyed by ``(calendar_id, version)``."""
        ...

    def load(
        self, calendar_id: str, *, version: str | None = None
    ) -> CalendarDefinition:
        """Load ``calendar_id`` (latest version when ``version is None``)."""
        ...

    def list_versions(self, calendar_id: str) -> tuple[str, ...]:
        """Return all stored version identifiers for ``calendar_id``."""
        ...

    def exists(self, calendar_id: str, *, version: str | None = None) -> bool:
        """Return ``True`` if ``calendar_id`` (and optional ``version``) exists in storage."""
        ...


@runtime_checkable
class CalendarRegistryProtocol(Protocol):
    """Structural interface for in-memory calendar registration and lookup."""

    def register(
        self,
        calendar: CalendarDefinition | CalendarProtocol,
        *,
        overwrite: bool = False,
    ) -> None:
        """Register ``calendar`` into this registry."""
        ...

    def get(
        self,
        calendar_id: str,
        *,
        version: str | None = None,
        as_of: UTCTimestamp | None = None,
    ) -> Any:
        """Retrieve ``calendar_id`` (optionally pinned to ``version`` or point-in-time ``as_of``)."""
        ...

    def contains(self, calendar_id: str) -> bool:
        """Return ``True`` if ``calendar_id`` is registered."""
        ...

    def calendar_ids(self) -> tuple[str, ...]:
        """Return all registered canonical calendar IDs."""
        ...


@runtime_checkable
class CalendarOverrideProtocol(Protocol):
    """Structural interface for managing emergency closures and schedule amendments."""

    def overrides_in_range(
        self,
        calendar_id: str,
        date_range: DateRange,
        *,
        as_of: UTCTimestamp | None = None,
    ) -> tuple[CalendarOverride, ...]:
        """Return active ``CalendarOverride`` entries in ``date_range`` known as of ``as_of``."""
        ...

    def apply_overrides(
        self,
        definition: CalendarDefinition,
        overrides: Sequence[CalendarOverride],
    ) -> CalendarDefinition:
        """Return a new ``CalendarDefinition`` incorporating ``overrides``."""
        ...


@runtime_checkable
class CalendarCacheProtocol(Protocol):
    """Structural interface for bounded or deterministic schedule evaluation caches."""

    def get_cached(self, key: str) -> Any | None:
        """Return the cached schedule artifact for ``key``, or ``None`` on cache miss."""
        ...

    def set_cached(self, key: str, value: Any) -> None:
        """Store ``value`` under ``key``."""
        ...

    def invalidate(self, calendar_id: str | None = None) -> None:
        """Invalidate cached entries for ``calendar_id`` (or all entries when ``None``)."""
        ...


@runtime_checkable
class CalendarSerialiserProtocol(Protocol):
    """Structural interface for deterministic wire encoding/decoding of calendars."""

    @property
    def format_name(self) -> str:
        """Canonical serialisation format name (e.g. ``'json'``, ``'yaml'``)."""
        ...

    def serialise(
        self, definition: CalendarDefinition
    ) -> str | bytes | Mapping[str, Any]:
        """Encode ``definition`` into its portable wire representation."""
        ...

    def deserialise(
        self, payload: str | bytes | Mapping[str, Any]
    ) -> CalendarDefinition:
        """Reconstruct a validated ``CalendarDefinition`` from ``payload``."""
        ...


# ---------------------------------------------------------------------------
# 4. Deterministic Clock, Version Resolution & Reference Data Protocols
# ---------------------------------------------------------------------------


@runtime_checkable
class ClockProtocol(Protocol):
    """Explicit time source preventing silent host-clock or OS local-timezone coupling."""

    def now_utc(self) -> UTCTimestamp:
        """Return the current unambiguous ``UTCTimestamp`` from this clock."""
        ...

    def now_local(self, tz_name: str) -> LocalTimestamp:
        """Return the current ``LocalTimestamp`` in explicit IANA timezone ``tz_name``."""
        ...

    def today_in(self, tz_name: str) -> date:
        """Return the current Gregorian ``date`` observed in explicit IANA timezone ``tz_name``."""
        ...


@dataclass(frozen=True, slots=True)
class FixedClock:
    """Deterministic pinned ``ClockProtocol`` implementation for unit tests and backtesting."""

    instant: UTCTimestamp

    def __init__(self, instant: UTCTimestamp | datetime | str) -> None:
        if isinstance(instant, UTCTimestamp):
            resolved = instant
        elif isinstance(instant, str):
            resolved = UTCTimestamp.from_iso(instant)
        elif type(instant) is datetime:
            resolved = UTCTimestamp(instant)
        else:
            raise TypeError(
                f"FixedClock requires UTCTimestamp, aware datetime, or ISO string, got {type(instant).__name__}."
            )
        object.__setattr__(self, "instant", resolved)

    def now_utc(self) -> UTCTimestamp:
        return self.instant

    def now_local(self, tz_name: str) -> LocalTimestamp:
        return self.instant.to_local(tz_name)

    def today_in(self, tz_name: str) -> date:
        return self.now_local(tz_name).naive.date()


@dataclass(frozen=True, slots=True)
class SystemUTCClock:
    """Explicit live UTC ``ClockProtocol`` that never reads the host OS local timezone."""

    def now_utc(self) -> UTCTimestamp:
        return UTCTimestamp(datetime.now(UTC))

    def now_local(self, tz_name: str) -> LocalTimestamp:
        return self.now_utc().to_local(tz_name)

    def today_in(self, tz_name: str) -> date:
        return self.now_local(tz_name).naive.date()


@runtime_checkable
class VersionResolverProtocol(Protocol):
    """Structural interface for point-in-time historical calendar version resolution."""

    def resolve_version(
        self,
        calendar_id: str,
        *,
        as_of: UTCTimestamp | date | None = None,
        policy: CalculationPolicy = CalculationPolicy.STRICT,
    ) -> CalendarVersion:
        """Select the ``CalendarVersion`` governing ``calendar_id`` as of ``as_of``."""
        ...

    def resolve_snapshot(
        self,
        calendar_id: str,
        *,
        as_of: UTCTimestamp,
    ) -> CalendarSnapshot:
        """Construct the point-in-time ``CalendarSnapshot`` for ``calendar_id`` at ``as_of``."""
        ...


@runtime_checkable
class ReferenceDataProviderProtocol(Protocol):
    """Structural interface for loading checksummed calendar reference datasets."""

    def load_resource(
        self,
        category: str,
        identifier: str,
        *,
        version: str | None = None,
    ) -> Mapping[str, Any]:
        """Load a structured reference dataset for ``(category, identifier)``."""
        ...

    def list_resources(self, category: str) -> tuple[str, ...]:
        """List all available resource identifiers within ``category``."""
        ...

    def manifest_checksum(self, category: str) -> str:
        """Return the cryptographic manifest digest for ``category``."""
        ...


ALL_CALENDAR_PROTOCOLS: tuple[type, ...] = (
    CalendarProtocol,
    BusinessCalendarProtocol,
    TradingCalendarProtocol,
    DeliveryCalendarProtocol,
    SettlementCalendarProtocol,
    PricingCalendarProtocol,
    HolidayProviderProtocol,
    SessionProviderProtocol,
    DateRuleProtocol,
    CalendarAdapterProtocol,
    CalendarStoreProtocol,
    CalendarRegistryProtocol,
    CalendarOverrideProtocol,
    CalendarCacheProtocol,
    CalendarSerialiserProtocol,
    ClockProtocol,
    VersionResolverProtocol,
    ReferenceDataProviderProtocol,
)


__all__ = (
    "ALL_CALENDAR_PROTOCOLS",
    "BusinessCalendarProtocol",
    "CalendarAdapterProtocol",
    "CalendarCacheProtocol",
    "CalendarOverrideProtocol",
    "CalendarProtocol",
    "CalendarRegistryProtocol",
    "CalendarSerialiserProtocol",
    "CalendarStoreProtocol",
    "ClockProtocol",
    "DateRuleProtocol",
    "DeliveryCalendarProtocol",
    "FixedClock",
    "HolidayProviderProtocol",
    "PricingCalendarProtocol",
    "ReferenceDataProviderProtocol",
    "SessionProviderProtocol",
    "SettlementCalendarProtocol",
    "SystemUTCClock",
    "TradingCalendarProtocol",
    "VersionResolverProtocol",
)
