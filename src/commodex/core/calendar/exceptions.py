"""Domain-specific exception hierarchy for Commodex calendars, sessions, and schedules.

Every exception inherits from :class:`CommodityCalendarError` and preserves structured
diagnostic metadata (``calendar_id``, ``requested_date``, ``calculation_rule``,
``version``, ``backend``, ``cause``, and ``details``) across in-process handling,
JSON error reporting, and cross-process ``pickle`` serialisation.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time
from types import MappingProxyType
from typing import Any


def _stringify_optional_id(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _json_safe_metadata(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if callable(getattr(value, "isoformat", None)):
        return value.isoformat()
    if callable(getattr(value, "to_wire", None)):
        return value.to_wire()
    if isinstance(value, (tuple, list)):
        return [_json_safe_metadata(item) for item in value]
    if isinstance(value, Mapping):
        return {str(k): _json_safe_metadata(v) for k, v in value.items()}
    return repr(value)


def _reconstruct_calendar_error(
    cls: type[CommodityCalendarError],
    message: str,
    calendar_id: str | None,
    requested_date: Any,
    calculation_rule: Any,
    version: str | None,
    backend: str | None,
    cause: BaseException | None,
    details: dict[str, Any],
) -> CommodityCalendarError:
    return cls(
        message,
        calendar_id=calendar_id,
        requested_date=requested_date,
        calculation_rule=calculation_rule,
        version=version,
        backend=backend,
        cause=cause,
        details=details,
    )


class CommodityCalendarError(Exception):
    """Root exception for all domain-specific Commodex calendar and schedule errors."""

    def __init__(
        self,
        message: str = "",
        *,
        calendar_id: Any = None,
        requested_date: Any = None,
        calculation_rule: Any = None,
        version: Any = None,
        backend: str | None = None,
        cause: BaseException | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message: str = str(message)
        self.calendar_id: str | None = _stringify_optional_id(calendar_id)
        self.requested_date: Any = requested_date
        self.calculation_rule: Any = calculation_rule
        self.version: str | None = _stringify_optional_id(version)
        self.backend: str | None = str(backend) if backend is not None else None
        self._explicit_cause: BaseException | None = cause
        if cause is not None and self.__cause__ is None:
            self.__cause__ = cause
        self.details: Mapping[str, Any] = MappingProxyType(
            dict(details) if details is not None else {}
        )

    @property
    def error_code(self) -> str:
        """Canonical exception class name for structured diagnostics and batch error collection."""
        return type(self).__name__

    @property
    def underlying_exception(self) -> BaseException | None:
        """Return the explicit ``cause`` or chained ``__cause__`` exception, if any."""
        return (
            self._explicit_cause if self._explicit_cause is not None else self.__cause__
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this error and its contextual metadata into a JSON-ready dictionary."""
        underlying = self.underlying_exception
        return {
            "error_code": self.error_code,
            "message": self.message,
            "calendar_id": self.calendar_id,
            "requested_date": _json_safe_metadata(self.requested_date),
            "calculation_rule": _json_safe_metadata(self.calculation_rule),
            "version": self.version,
            "backend": self.backend,
            "underlying_exception": (
                {"type": type(underlying).__name__, "message": str(underlying)}
                if underlying is not None
                else None
            ),
            "details": _json_safe_metadata(dict(self.details)),
        }

    def __reduce__(self) -> tuple[Any, ...]:
        return (
            _reconstruct_calendar_error,
            (
                type(self),
                self.message,
                self.calendar_id,
                self.requested_date,
                self.calculation_rule,
                self.version,
                self.backend,
                self._explicit_cause,
                dict(self.details),
            ),
        )


# ---------------------------------------------------------------------------
# 1. CalendarDefinitionError
# ---------------------------------------------------------------------------


class CalendarDefinitionError(CommodityCalendarError):
    """Base error for calendar specification, registration, immutability, and version issues."""


class InvalidCalendarError(CalendarDefinitionError, ValueError):
    """Raised when a calendar definition violates structural or domain invariants."""


class UnknownCalendarError(CalendarDefinitionError, ValueError):
    """Raised when a requested calendar identifier or version is not registered."""


class DuplicateCalendarError(CalendarDefinitionError, ValueError):
    """Raised when registering a calendar that collides with an existing entry without overwrite."""


class CalendarFrozenError(CalendarDefinitionError, RuntimeError):
    """Raised when attempting to mutate or register definitions on a frozen calendar registry."""


class CalendarVersionMismatchError(CalendarDefinitionError, ValueError):
    """Raised when calendar version or definition hash contracts disagree."""


# ---------------------------------------------------------------------------
# 2. DateCalculationError
# ---------------------------------------------------------------------------


class DateCalculationError(CommodityCalendarError):
    """Base error for date arithmetic, offsets, tenors, and declarative rule evaluation."""


class InvalidDateError(DateCalculationError, ValueError):
    """Raised when a date representation or calendar date value is invalid."""


class DateOutOfRangeError(DateCalculationError, ValueError):
    """Raised when a date falls outside a calendar's declared validity bounds."""


class DateOverflowError(DateCalculationError, OverflowError, ValueError):
    """Raised when a date calculation overflows representable Gregorian bounds (1..9999)."""


class InvalidDateRangeError(DateCalculationError, ValueError):
    """Raised when a DateRange violates half-open ordering or contiguity requirements."""


class InvalidOffsetError(DateCalculationError, ValueError):
    """Raised when a calendar, business, or trading offset specification is invalid."""


class TenorError(CommodityCalendarError):
    """Base error for canonical contract tenor construction and arithmetic."""


class InvalidTenorError(DateCalculationError, TenorError, ValueError):
    """Raised when a contract maturity tenor or prompt code cannot be parsed or resolved."""


class InvalidDateRuleError(DateCalculationError, ValueError):
    """Raised when a declarative DateRule definition has inconsistent or unsupported parameters."""


class CircularDateRuleError(DateCalculationError, ValueError):
    """Raised when composite or conditional date rules form a dependency cycle."""


class DateRuleEvaluationError(DateCalculationError, ValueError):
    """Raised when evaluating a syntactically valid DateRule fails for a specific anchor."""


class NoBusinessDayError(DateCalculationError, ValueError):
    """Raised when no qualifying business day exists within search or month bounds."""


# ---------------------------------------------------------------------------
# 2b. PromptCodeError, TenorError, ContractCycleError, PromptDateError, ContractStripError
# ---------------------------------------------------------------------------


class PromptCodeError(CommodityCalendarError):
    """Base error for contract code encoding, decoding, parsing, and year resolution."""


class InvalidPromptCodeError(PromptCodeError, ValueError):
    """Raised when a contract prompt string is syntactically invalid."""


class InvalidMonthCodeError(PromptCodeError, ValueError):
    """Raised when a futures month code, number, or token is invalid."""


class InvalidYearCodeError(PromptCodeError, ValueError):
    """Raised when a contract year encoding or year resolution context is invalid."""


class AmbiguousPromptCodeError(PromptCodeError, ValueError):
    """Raised when a prompt code matches multiple incompatible tenor interpretations."""


class AmbiguousContractYearError(PromptCodeError, ValueError):
    """Raised when an abbreviated contract year cannot be uniquely resolved."""


class UnsupportedNotationError(PromptCodeError, ValueError):
    """Raised when a notation is disallowed by the selected prompt notation profile."""


class MissingResolutionContextError(PromptCodeError, ValueError):
    """Raised when resolving a relative or abbreviated prompt without required context."""


class InvalidSeasonError(TenorError, ValueError):
    """Raised when a seasonal or operational commodity year definition is invalid."""


class InvalidVintageError(TenorError, ValueError):
    """Raised when an environmental or compliance vintage year is invalid."""


class InvalidWeekError(TenorError, ValueError):
    """Raised when an ISO week number or weekly tenor boundary is invalid."""


class IncompatibleTenorError(TenorError, TypeError, ValueError):
    """Raised when combining or comparing incompatible tenor representations."""


class TenorOverflowError(TenorError, DateOverflowError):
    """Raised when tenor offset arithmetic overflows Gregorian date bounds (1..9999)."""


class UnresolvedRelativeTenorError(TenorError, ValueError):
    """Raised when attempting to resolve a relative tenor without explicit context."""


class ContractCycleError(CommodityCalendarError):
    """Base error for product contract cycles, listing rules, and maturities."""


class InvalidCycleError(ContractCycleError, ValueError):
    """Raised when a contract cycle specification violates structural or temporal invariants."""


class UnknownCycleError(ContractCycleError, ValueError):
    """Raised when a requested product or exchange contract cycle is not registered."""


class InvalidListingRuleError(ContractCycleError, ValueError):
    """Raised when a contract listing rule or horizon definition is invalid."""


class ConflictingListingRuleError(ContractCycleError, ValueError):
    """Raised when listing or exclusion rules produce contradictory contract statuses."""


class UnsupportedContractMonthError(ContractCycleError, ValueError):
    """Raised when a contract month is not eligible under a product cycle."""


class ContractNotListedError(ContractCycleError, ValueError):
    """Raised when a valid/eligible tenor is not formally listed under the active rules."""


class ListingDataUnavailableError(ContractCycleError, ValueError):
    """Raised when required contract listing inventory or historical event data is unavailable."""


class ListingHorizonExceededError(ContractCycleError, ValueError):
    """Raised when requested contracts lie beyond the cycle's listing horizon."""


class PromptDateError(CommodityCalendarError):
    """Base error for irregular/LME prompt-date resolution and curve generation."""


class InvalidPromptDateError(PromptDateError, ValueError):
    """Raised when a prompt date violates exchange prompt eligibility rules."""


class PromptDateUnavailableError(PromptDateError, ValueError):
    """Raised when an irregular prompt date cannot be resolved from the calendar."""


class InvalidPromptHorizonError(PromptDateError, ValueError):
    """Raised when an LME or rolling prompt exceeds product-specific maximum horizon."""


class ConflictingPromptOverrideError(PromptDateError, ValueError):
    """Raised when prompt exclusion and retention overrides conflict for the same date."""


class ContractStripError(CommodityCalendarError):
    """Base error for multi-period contract strip composition and validation."""


class InvalidStripError(ContractStripError, ValueError):
    """Raised when a contract strip is empty or structurally invalid."""


class DuplicateTenorError(ContractStripError, ValueError):
    """Raised when a contract strip contains duplicate component tenors."""


class NonContiguousStripError(ContractStripError, ValueError):
    """Raised when contiguity is required across non-adjacent strip components."""


class IncompatibleStripComponentsError(ContractStripError, TypeError, ValueError):
    """Raised when a strip combines incompatible component tenor granularities or products."""


# ---------------------------------------------------------------------------
# 3. TimezoneError
# ---------------------------------------------------------------------------


class TimezoneError(CommodityCalendarError):
    """Base error for IANA timezone resolution, naive timestamps, and DST transitions."""


class UnknownTimezoneError(TimezoneError, ValueError):
    """Raised when an IANA timezone identifier cannot be resolved."""


class NaiveDatetimeError(TimezoneError, ValueError):
    """Raised when a timezone-naive datetime is supplied where an aware instant is required."""


class AmbiguousLocalTimeError(TimezoneError, ValueError):
    """Raised when a repeated fall-back DST local wall time is encountered under RAISE policy."""


class NonexistentLocalTimeError(TimezoneError, ValueError):
    """Raised when a skipped spring-forward DST local wall time is encountered under RAISE policy."""


class TimezoneVersionMismatchError(TimezoneError, ValueError):
    """Raised when IANA tzdata database version mismatches pinned provenance requirements."""


# ---------------------------------------------------------------------------
# 4. HolidayError
# ---------------------------------------------------------------------------


class HolidayError(CommodityCalendarError):
    """Base error for holiday rule specification, collisions, and schedule lookup."""


class InvalidHolidayRuleError(HolidayError, ValueError):
    """Raised when a recurring HolidayRule has invalid parameters or bounds."""


class HolidayCollisionError(HolidayError, ValueError):
    """Raised when conflicting holiday rules or observance shifts collide without resolution policy."""


class HolidayDataUnavailableError(HolidayError, ValueError):
    """Raised when empirical or lunar/tabular holiday data is unavailable for a requested year."""


class UnsupportedHolidayRuleError(HolidayError, ValueError):
    """Raised when an external or custom holiday rule construct is unsupported."""


# ---------------------------------------------------------------------------
# 5. SessionError
# ---------------------------------------------------------------------------


class SessionError(CommodityCalendarError):
    """Base error for trading-session templates, segments, and trade-date mapping."""


class InvalidSessionError(SessionError, ValueError):
    """Raised when a TradingSession or SessionTemplate violates structural invariants."""


class SessionOverlapError(SessionError, ValueError):
    """Raised when intraday or overnight session segments overlap illegally."""


class SessionNotFoundError(SessionError, ValueError):
    """Raised when no trading session exists for a requested date or timestamp."""


class InvalidSessionIntervalError(SessionError, ValueError):
    """Raised when a SessionInterval is empty, inverted, or malformed."""


class InvalidTradeDateError(SessionError, ValueError):
    """Raised when a trade date is non-trading or incompatible with a session schedule."""


class SessionDataUnavailableError(SessionError, ValueError):
    """Raised when historical or intraday session schedules are unavailable."""


# ---------------------------------------------------------------------------
# 6. IntervalError
# ---------------------------------------------------------------------------


class IntervalError(CommodityCalendarError):
    """Base error for timestamp intervals, interval sets, and duration calculations."""


class InvalidIntervalError(IntervalError, ValueError):
    """Raised when a TimeInterval or IntervalSet violates ordering or contiguity invariants."""


class IncompatibleIntervalError(IntervalError, TypeError, ValueError):
    """Raised when combining incompatible interval kinds (e.g. DateRange with TimeInterval)."""


class InvalidDurationError(IntervalError, ValueError):
    """Raised when a duration or DurationBasis calculation is negative, non-finite, or invalid."""


# ---------------------------------------------------------------------------
# 7. CalendarDataError
# ---------------------------------------------------------------------------


class CalendarDataError(CommodityCalendarError):
    """Base error for reference datasets, historical coverage, and override integrity."""


class MissingReferenceDataError(CalendarDataError, ValueError):
    """Raised when a required calendar reference dataset or manifest resource is missing."""


class ReferenceDataIntegrityError(CalendarDataError, ValueError):
    """Raised when reference data checksums, manifests, or invariants fail verification."""


class CalendarCoverageError(CalendarDataError, ValueError):
    """Raised when a calendar schedule does not cover the requested date horizon."""


class HistoricalDataUnavailableError(CalendarDataError, ValueError):
    """Raised when point-in-time historical schedule data is unavailable for ``as_of``."""


class UnconfirmedCalendarError(CalendarDataError, ValueError):
    """Raised under STRICT policy when relying on a provisional, projected, or unverified schedule."""


class ConflictingOverrideError(CalendarDataError, ValueError):
    """Raised when two calendar overrides specify contradictory actions for the same date/session."""


# ---------------------------------------------------------------------------
# 8. CalendarConfigurationError
# ---------------------------------------------------------------------------


class CalendarConfigurationError(CommodityCalendarError):
    """Base error for desk/tenant calendar configuration loading and transactions."""


class InvalidConfigurationError(CalendarConfigurationError, ValueError):
    """Raised when calendar configuration settings or policy combinations are invalid."""


class ConfigurationSchemaError(CalendarConfigurationError, ValueError):
    """Raised when a JSON/YAML/mapping calendar configuration violates schema requirements."""


class ConfigurationTransactionError(CalendarConfigurationError, RuntimeError):
    """Raised when an atomic calendar configuration update fails and rolls back."""


# ---------------------------------------------------------------------------
# 9. CalendarSerialisationError
# ---------------------------------------------------------------------------


class CalendarSerialisationError(CommodityCalendarError):
    """Base error for wire encoding, decoding, and schema-version compatibility."""


class InvalidSchemaVersionError(CalendarSerialisationError, ValueError):
    """Raised when a serialised calendar payload carries an unsupported schema version."""


class InvalidCalendarPayloadError(CalendarSerialisationError, ValueError):
    """Raised when a serialised calendar payload is malformed or fails validation."""


class UnsupportedSerialisationError(CalendarSerialisationError, ValueError):
    """Raised when a requested serialisation format or object type is unsupported."""


# ---------------------------------------------------------------------------
# 10. CalendarBackendError
# ---------------------------------------------------------------------------


class CalendarBackendError(CommodityCalendarError):
    """Base error for optional third-party calendar adapters (exchange_calendars, pmc, etc.)."""


class BackendUnavailableError(CalendarBackendError, RuntimeError):
    """Raised when an optional external calendar backend package is not installed."""


class BackendCompatibilityError(CalendarBackendError, ValueError):
    """Raised when an installed external backend version or semantics is incompatible."""


class BackendDataError(CalendarBackendError, ValueError):
    """Raised when an external calendar backend returns inconsistent or invalid schedule data."""


# ---------------------------------------------------------------------------
# 11. BatchCalendarError
# ---------------------------------------------------------------------------


class BatchCalendarError(CommodityCalendarError):
    """Base error for vectorised/tabular calendar operations across arrays and DataFrames."""


class BatchInputError(BatchCalendarError, ValueError):
    """Raised when batch inputs have invalid shapes, dtypes, or mismatched lengths."""


class BatchCalculationError(BatchCalendarError, RuntimeError):
    """Raised when one or more elements fail during batch calendar evaluation."""


ALL_CALENDAR_EXCEPTIONS: tuple[type[CommodityCalendarError], ...] = (
    CommodityCalendarError,
    CalendarDefinitionError,
    InvalidCalendarError,
    UnknownCalendarError,
    DuplicateCalendarError,
    CalendarFrozenError,
    CalendarVersionMismatchError,
    DateCalculationError,
    InvalidDateError,
    DateOutOfRangeError,
    DateOverflowError,
    InvalidDateRangeError,
    InvalidOffsetError,
    InvalidTenorError,
    InvalidDateRuleError,
    CircularDateRuleError,
    DateRuleEvaluationError,
    NoBusinessDayError,
    TimezoneError,
    UnknownTimezoneError,
    NaiveDatetimeError,
    AmbiguousLocalTimeError,
    NonexistentLocalTimeError,
    TimezoneVersionMismatchError,
    HolidayError,
    InvalidHolidayRuleError,
    HolidayCollisionError,
    HolidayDataUnavailableError,
    UnsupportedHolidayRuleError,
    SessionError,
    InvalidSessionError,
    SessionOverlapError,
    SessionNotFoundError,
    InvalidSessionIntervalError,
    InvalidTradeDateError,
    SessionDataUnavailableError,
    IntervalError,
    InvalidIntervalError,
    IncompatibleIntervalError,
    InvalidDurationError,
    CalendarDataError,
    MissingReferenceDataError,
    ReferenceDataIntegrityError,
    CalendarCoverageError,
    HistoricalDataUnavailableError,
    UnconfirmedCalendarError,
    ConflictingOverrideError,
    CalendarConfigurationError,
    InvalidConfigurationError,
    ConfigurationSchemaError,
    ConfigurationTransactionError,
    CalendarSerialisationError,
    InvalidSchemaVersionError,
    InvalidCalendarPayloadError,
    UnsupportedSerialisationError,
    CalendarBackendError,
    BackendUnavailableError,
    BackendCompatibilityError,
    BackendDataError,
    BatchCalendarError,
    BatchInputError,
    BatchCalculationError,
    PromptCodeError,
    InvalidPromptCodeError,
    InvalidMonthCodeError,
    InvalidYearCodeError,
    AmbiguousPromptCodeError,
    AmbiguousContractYearError,
    UnsupportedNotationError,
    MissingResolutionContextError,
    TenorError,
    InvalidSeasonError,
    InvalidVintageError,
    InvalidWeekError,
    IncompatibleTenorError,
    TenorOverflowError,
    UnresolvedRelativeTenorError,
    ContractCycleError,
    InvalidCycleError,
    UnknownCycleError,
    InvalidListingRuleError,
    ConflictingListingRuleError,
    UnsupportedContractMonthError,
    ContractNotListedError,
    ListingDataUnavailableError,
    ListingHorizonExceededError,
    PromptDateError,
    InvalidPromptDateError,
    PromptDateUnavailableError,
    InvalidPromptHorizonError,
    ConflictingPromptOverrideError,
    ContractStripError,
    InvalidStripError,
    DuplicateTenorError,
    NonContiguousStripError,
    IncompatibleStripComponentsError,
)


__all__ = (
    "ALL_CALENDAR_EXCEPTIONS",
    "AmbiguousContractYearError",
    "AmbiguousLocalTimeError",
    "AmbiguousPromptCodeError",
    "BackendCompatibilityError",
    "BackendDataError",
    "BackendUnavailableError",
    "BatchCalculationError",
    "BatchCalendarError",
    "BatchInputError",
    "CalendarBackendError",
    "CalendarConfigurationError",
    "CalendarCoverageError",
    "CalendarDataError",
    "CalendarDefinitionError",
    "CalendarFrozenError",
    "CalendarSerialisationError",
    "CalendarVersionMismatchError",
    "CircularDateRuleError",
    "CommodityCalendarError",
    "ConfigurationSchemaError",
    "ConfigurationTransactionError",
    "ConflictingListingRuleError",
    "ConflictingOverrideError",
    "ConflictingPromptOverrideError",
    "ContractCycleError",
    "ContractNotListedError",
    "ContractStripError",
    "DateCalculationError",
    "DateOutOfRangeError",
    "DateOverflowError",
    "DateRuleEvaluationError",
    "DuplicateCalendarError",
    "DuplicateTenorError",
    "HistoricalDataUnavailableError",
    "HolidayCollisionError",
    "HolidayDataUnavailableError",
    "HolidayError",
    "IncompatibleIntervalError",
    "IncompatibleStripComponentsError",
    "IncompatibleTenorError",
    "InvalidCalendarError",
    "InvalidCalendarPayloadError",
    "InvalidConfigurationError",
    "InvalidCycleError",
    "InvalidDateError",
    "InvalidDateRangeError",
    "InvalidDateRuleError",
    "InvalidDurationError",
    "InvalidHolidayRuleError",
    "InvalidIntervalError",
    "InvalidListingRuleError",
    "InvalidMonthCodeError",
    "InvalidOffsetError",
    "InvalidPromptCodeError",
    "InvalidPromptDateError",
    "InvalidPromptHorizonError",
    "InvalidSchemaVersionError",
    "InvalidSeasonError",
    "InvalidSessionError",
    "InvalidSessionIntervalError",
    "InvalidStripError",
    "InvalidTenorError",
    "InvalidTradeDateError",
    "InvalidVintageError",
    "InvalidWeekError",
    "InvalidYearCodeError",
    "ListingDataUnavailableError",
    "ListingHorizonExceededError",
    "MissingReferenceDataError",
    "MissingResolutionContextError",
    "NaiveDatetimeError",
    "NoBusinessDayError",
    "NonContiguousStripError",
    "NonexistentLocalTimeError",
    "PromptCodeError",
    "PromptDateError",
    "PromptDateUnavailableError",
    "ReferenceDataIntegrityError",
    "SessionDataUnavailableError",
    "SessionError",
    "SessionNotFoundError",
    "SessionOverlapError",
    "TenorError",
    "TenorOverflowError",
    "TimezoneError",
    "TimezoneVersionMismatchError",
    "UnconfirmedCalendarError",
    "UnknownCalendarError",
    "UnknownCycleError",
    "UnknownTimezoneError",
    "UnresolvedRelativeTenorError",
    "UnsupportedContractMonthError",
    "UnsupportedHolidayRuleError",
    "UnsupportedNotationError",
    "UnsupportedSerialisationError",
)
