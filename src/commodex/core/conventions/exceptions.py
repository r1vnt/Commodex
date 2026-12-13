"""Structured exception and warning hierarchy for the Commodex conventions package.

Provides a unified, machine-readable error taxonomy rooted at :class:`CommodexError`
and :class:`ConventionError`, a filterable Python warning hierarchy rooted at
:class:`ConventionWarning`, credential/confidential-data redaction, batch error
reporting, and interoperability helpers for Commodex Units and Calendar exceptions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
import re
from typing import Any, ClassVar
import warnings

from ..calendar.exceptions import CommodityCalendarError
from ..units.exceptions import CommodityUnitError

__all__ = (
    "ALL_CONVENTION_EXCEPTIONS",
    "ALL_CONVENTION_WARNINGS",
    "AmbiguousConventionError",
    "BatchConventionError",
    "BatchErrorCollector",
    "BatchErrorItem",
    "CircularConventionReferenceError",
    "CommodexError",
    "ConflictingConventionError",
    "ConflictingOverrideError",
    "ConventionAliasError",
    "ConventionAlreadyRegisteredError",
    "ConventionCalculationError",
    "ConventionDependencyError",
    "ConventionDeserialisationError",
    "ConventionError",
    "ConventionFallbackError",
    "ConventionFallbackWarning",
    "ConventionFamilyNotFoundError",
    "ConventionMigrationError",
    "ConventionNotApplicableError",
    "ConventionNotFoundError",
    "ConventionOverrideError",
    "ConventionOverrideWarning",
    "ConventionPrecisionWarning",
    "ConventionProviderError",
    "ConventionProviderNotFoundError",
    "ConventionProviderUnavailableError",
    "ConventionRegistryError",
    "ConventionRegistryFrozenError",
    "ConventionResolutionError",
    "ConventionSerialisationError",
    "ConventionSupersessionError",
    "ConventionValidationError",
    "ConventionVersionError",
    "ConventionVersionNotFoundError",
    "ConventionVersionWarning",
    "ConventionWarning",
    "DeprecatedConventionWarning",
    "DuplicateConventionError",
    "HistoricalConventionUnavailableError",
    "IncompatibleConventionError",
    "IncompatibleConventionVersionError",
    "InvalidAccrualPeriodError",
    "InvalidConventionContextError",
    "InvalidConventionError",
    "InvalidConventionParameterError",
    "InvalidConventionPayloadError",
    "InvalidConventionReferenceError",
    "InvalidConventionVersionError",
    "InvalidDayCountError",
    "InvalidOverrideError",
    "InvalidPricingReferenceError",
    "InvalidProviderResponseError",
    "InvalidSettlementError",
    "MissingConventionContextError",
    "MissingConventionParameterError",
    "MissingSettlementInputError",
    "OverlappingEffectivePeriodError",
    "OverrideNotPermittedError",
    "OverrideTargetNotFoundError",
    "ProtectedConventionFieldError",
    "REDACTED_VALUE",
    "SyntheticConventionWarning",
    "UnsupportedConventionTypeError",
    "UnsupportedSchemaVersionError",
    "UnverifiedConventionWarning",
    "emit_convention_warning",
    "sanitize_context",
    "wrap_dependency_error",
)

REDACTED_VALUE: str = "[REDACTED]"

_SENSITIVE_KEY_EXACT_TOKENS: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "secrets",
        "token",
        "tokens",
        "apikey",
        "authorization",
        "bearer",
        "credential",
        "credentials",
        "cookie",
        "cookies",
        "confidential",
        "nda",
        "dsn",
    }
)

_SENSITIVE_KEY_PHRASES: tuple[str, ...] = (
    "api_key",
    "auth_header",
    "private_key",
    "access_key",
    "session_key",
    "client_secret",
    "counterparty_price",
    "contract_price",
    "private_terms",
    "proprietary_terms",
    "connection_string",
)

_BEARER_OR_BASIC_RE = re.compile(
    r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{4,}"
)
_URL_CREDENTIAL_RE = re.compile(
    r"(?i)([a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@"
)


def _is_sensitive_key(key: str) -> bool:
    parts = [p for p in re.split(r"[^a-z0-9]+", key.strip().lower()) if p]
    if any(p in _SENSITIVE_KEY_EXACT_TOKENS for p in parts):
        return True
    normalised = "_".join(parts)
    return any(phrase in normalised for phrase in _SENSITIVE_KEY_PHRASES)


def _redact_string(text: str) -> str:
    masked = _BEARER_OR_BASIC_RE.sub(r"\1 " + REDACTED_VALUE, text)
    masked = _URL_CREDENTIAL_RE.sub(r"\1" + REDACTED_VALUE + ":" + REDACTED_VALUE + "@", masked)
    return masked


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _redact_string(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Fraction):
        return f"{value.numerator}/{value.denominator}"
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        if isinstance(value, (set, frozenset)):
            items = sorted(items, key=lambda x: str(x))
        return [_json_safe(item) for item in items]
    if isinstance(value, Mapping):
        return sanitize_context(value)
    return _redact_string(str(value))


def sanitize_context(context: Mapping[str, object] | None) -> dict[str, Any]:
    """Return a JSON-safe shallow/recursive copy of ``context`` with secrets redacted."""
    if not context:
        return {}
    cleaned: dict[str, Any] = {}
    for raw_key, raw_value in context.items():
        key = str(raw_key)
        if _is_sensitive_key(key):
            cleaned[key] = REDACTED_VALUE
        else:
            cleaned[key] = _json_safe(raw_value)
    return cleaned


def _stringify_optional(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        return str(value.value)
    text = str(value).strip()
    return text or None


def _clean_tuple(values: Iterable[Any] | None) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)):
        return (str(values),)
    out: list[str] = []
    for item in values:
        if isinstance(item, Enum):
            out.append(str(item.value))
        else:
            out.append(str(item))
    return tuple(out)


def _format_context_label(key: str) -> str:
    label = key.replace("_", " ").strip()
    if not label:
        return key
    return label[0].upper() + label[1:]


def _reconstruct_convention_error(
    cls: type[ConventionError],
    message: str,
    code: str | None,
    convention_id: str | None,
    family: str | None,
    field: str | None,
    context: dict[str, Any],
    candidates: tuple[str, ...],
    requested_version: str | None,
    available_versions: tuple[str, ...],
    recoverable: bool,
    cause: BaseException | None,
) -> ConventionError:
    return cls(
        message,
        code=code,
        convention_id=convention_id,
        family=family,
        field=field,
        context=context,
        candidates=candidates,
        requested_version=requested_version,
        available_versions=available_versions,
        recoverable=recoverable,
        cause=cause,
    )


# ---------------------------------------------------------------------------
# Root Exceptions
# ---------------------------------------------------------------------------


class CommodexError(Exception):
    """Base exception for Commodex domain errors."""


class ConventionError(CommodexError):
    """Structured base exception for all Commodex convention errors.

    Carries machine-readable error codes, convention identifiers, family and field
    names, sanitized context metadata, conflicting candidate lists, requested vs.
    available versions, recoverability classification, and chained causes.
    """

    default_code: ClassVar[str] = "CONV_000"
    default_recoverable: ClassVar[bool] = False

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        convention_id: Any = None,
        family: Any = None,
        field: str | None = None,
        context: Mapping[str, object] | None = None,
        candidates: Iterable[Any] | None = None,
        requested_version: Any = None,
        available_versions: Iterable[Any] | None = None,
        recoverable: bool | None = None,
        cause: BaseException | None = None,
    ) -> None:
        self.message: str = _redact_string(str(message))
        self.code: str = str(code).strip() if code is not None and str(code).strip() else self.default_code
        self.convention_id: str | None = _stringify_optional(convention_id)
        self.family: str | None = _stringify_optional(family)
        self.field: str | None = _stringify_optional(field)
        self.context: dict[str, Any] = sanitize_context(context)
        self.candidates: tuple[str, ...] = _clean_tuple(candidates)
        self.requested_version: str | None = _stringify_optional(requested_version)
        self.available_versions: tuple[str, ...] = _clean_tuple(available_versions)
        self.recoverable: bool = self.default_recoverable if recoverable is None else bool(recoverable)
        self._explicit_cause: BaseException | None = cause
        if cause is not None and self.__cause__ is None:
            self.__cause__ = cause
        super().__init__(self.message)

    @property
    def error_code(self) -> str:
        """Alias for ``self.code`` for parity with Calendar structured diagnostics."""
        return self.code

    @property
    def underlying_exception(self) -> BaseException | None:
        """Return the explicit ``cause`` or Python ``__cause__`` exception, if any."""
        return self._explicit_cause if self._explicit_cause is not None else self.__cause__

    def _has_structured_details(self) -> bool:
        return bool(
            self.convention_id is not None
            or self.family is not None
            or self.field is not None
            or self.context
            or self.candidates
            or self.requested_version is not None
            or self.available_versions
        )

    def format_report(self) -> str:
        """Render a multi-line diagnostic report including code, context, candidates, and versions."""
        lines: list[str] = [f"{type(self).__name__} [{self.code}]"]

        meta_lines: list[str] = []
        if self.convention_id is not None:
            meta_lines.append(f"Convention: {self.convention_id}")
        if self.family is not None:
            meta_lines.append(f"Family: {self.family}")
        if self.field is not None:
            meta_lines.append(f"Field: {self.field}")
        if self.requested_version is not None:
            meta_lines.append(f"Requested version: {self.requested_version}")
        if self.available_versions:
            meta_lines.append(f"Available versions: {', '.join(self.available_versions)}")
        for key, value in self.context.items():
            meta_lines.append(f"{_format_context_label(key)}: {value}")

        if meta_lines:
            lines.append("")
            lines.extend(meta_lines)

        if self.candidates:
            lines.append("")
            lines.append("Conflicting candidates:")
            for candidate in self.candidates:
                lines.append(f"    {candidate}")

        lines.append("")
        lines.append("Reason:")
        for part in self.message.splitlines() or [""]:
            lines.append(f"    {part}")

        return "\n".join(lines)

    def __str__(self) -> str:
        if self._has_structured_details():
            return self.format_report()
        return self.message

    def to_dict(self) -> dict[str, Any]:
        """Serialise this exception and its sanitized metadata into a JSON-ready dictionary."""
        underlying = self.underlying_exception
        return {
            "error_type": type(self).__name__,
            "code": self.code,
            "message": self.message,
            "convention_id": self.convention_id,
            "family": self.family,
            "field": self.field,
            "candidates": list(self.candidates),
            "requested_version": self.requested_version,
            "available_versions": list(self.available_versions),
            "recoverable": self.recoverable,
            "context": dict(self.context),
            "underlying_exception": (
                {
                    "type": type(underlying).__name__,
                    "message": _redact_string(str(underlying)),
                }
                if underlying is not None
                else None
            ),
        }

    def __reduce__(self) -> tuple[Any, ...]:
        return (
            _reconstruct_convention_error,
            (
                type(self),
                self.message,
                self.code,
                self.convention_id,
                self.family,
                self.field,
                dict(self.context),
                self.candidates,
                self.requested_version,
                self.available_versions,
                self.recoverable,
                self._explicit_cause,
            ),
        )


# ---------------------------------------------------------------------------
# 1. Validation Errors
# ---------------------------------------------------------------------------


class ConventionValidationError(ConventionError, ValueError):
    """Base error for technical or contractual convention validation failures.

    Supports both the standard ``ConventionValidationError(message, **meta)``
    signature and the two-argument ``ConventionValidationError(category, message)``
    form used by :mod:`commodex.core.conventions.validation`.
    """

    default_code: ClassVar[str] = "CONV_VAL_001"

    def __init__(
        self,
        message: str,
        detail: str | None = None,
        *,
        category: str | None = None,
        code: str | None = None,
        convention_id: Any = None,
        family: Any = None,
        field: str | None = None,
        context: Mapping[str, object] | None = None,
        candidates: Iterable[Any] | None = None,
        requested_version: Any = None,
        available_versions: Iterable[Any] | None = None,
        recoverable: bool | None = None,
        cause: BaseException | None = None,
    ) -> None:
        if detail is not None:
            resolved_category = str(message)
            resolved_message = f"{resolved_category}: {detail}"
        else:
            resolved_category = category
            resolved_message = str(message)
        self.category: str | None = resolved_category
        super().__init__(
            resolved_message,
            code=code,
            convention_id=convention_id,
            family=family,
            field=field,
            context=context,
            candidates=candidates,
            requested_version=requested_version,
            available_versions=available_versions,
            recoverable=recoverable,
            cause=cause,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload["category"] = self.category
        return payload


class InvalidConventionError(ConventionValidationError):
    """Raised when a convention definition violates structural or domain invariants."""

    default_code: ClassVar[str] = "CONV_VAL_002"


class InvalidConventionParameterError(ConventionValidationError):
    """Raised when a convention parameter has an invalid type, unit, or value."""

    default_code: ClassVar[str] = "CONV_VAL_003"


class MissingConventionParameterError(ConventionValidationError):
    """Raised when a required convention parameter is absent."""

    default_code: ClassVar[str] = "CONV_VAL_004"


class InvalidConventionContextError(ConventionValidationError):
    """Raised when a supplied convention context contains malformed or inconsistent fields."""

    default_code: ClassVar[str] = "CONV_VAL_005"


class IncompatibleConventionError(ConventionValidationError):
    """Raised when two or more conventions are mutually incompatible across families or units."""

    default_code: ClassVar[str] = "CONV_VAL_006"


class InvalidConventionReferenceError(ConventionValidationError):
    """Raised when a convention reference identifier or version constraint is malformed."""

    default_code: ClassVar[str] = "CONV_VAL_007"


# ---------------------------------------------------------------------------
# 2. Registry Errors
# ---------------------------------------------------------------------------


class ConventionRegistryError(ConventionError):
    """Base error for convention registry storage, lookup, alias, and lifecycle issues."""

    default_code: ClassVar[str] = "CONV_REG_001"


class ConventionNotFoundError(ConventionRegistryError, ValueError):
    """Raised when a requested convention identifier cannot be found."""

    default_code: ClassVar[str] = "CONV_REG_002"


class DuplicateConventionError(ConventionRegistryError, ValueError):
    """Raised when duplicate convention definitions collide in a registry or import batch."""

    default_code: ClassVar[str] = "CONV_REG_003"


class ConventionAlreadyRegisteredError(DuplicateConventionError):
    """Raised when registering a convention that already exists without explicit overwrite."""

    default_code: ClassVar[str] = "CONV_REG_004"


class ConventionFamilyNotFoundError(ConventionRegistryError, ValueError):
    """Raised when a requested convention family is unknown or not registered."""

    default_code: ClassVar[str] = "CONV_REG_005"


class ConventionAliasError(ConventionRegistryError, ValueError):
    """Raised when a convention alias is invalid, conflicting, or points to a missing target."""

    default_code: ClassVar[str] = "CONV_REG_006"


class ConventionRegistryFrozenError(ConventionRegistryError, RuntimeError):
    """Raised when attempting to mutate an immutable or frozen convention registry."""

    default_code: ClassVar[str] = "CONV_REG_007"


# ---------------------------------------------------------------------------
# 3. Resolution Errors
# ---------------------------------------------------------------------------


class ConventionResolutionError(ConventionError, ValueError):
    """Base error raised when convention resolution cannot produce a valid unique convention."""

    default_code: ClassVar[str] = "CONV_RES_001"


class AmbiguousConventionError(ConventionResolutionError):
    """Raised when multiple equally ranked convention candidates match without a tie-breaker."""

    default_code: ClassVar[str] = "CONV_RES_002"


class ConflictingConventionError(ConventionResolutionError):
    """Raised when matched conventions impose contradictory contractual or market requirements."""

    default_code: ClassVar[str] = "CONV_RES_003"


class ConventionNotApplicableError(ConventionResolutionError):
    """Raised when a convention does not apply to the supplied context or effective period."""

    default_code: ClassVar[str] = "CONV_RES_004"


class MissingConventionContextError(ConventionResolutionError):
    """Raised when required resolution context fields are absent."""

    default_code: ClassVar[str] = "CONV_RES_005"


class ConventionFallbackError(ConventionResolutionError):
    """Raised when resolution fallback fails or is disallowed by the active resolution policy."""

    default_code: ClassVar[str] = "CONV_RES_006"


class CircularConventionReferenceError(ConventionResolutionError):
    """Raised when convention aliases or references form a dependency cycle."""

    default_code: ClassVar[str] = "CONV_RES_007"


# ---------------------------------------------------------------------------
# 4. Override Errors
# ---------------------------------------------------------------------------


class ConventionOverrideError(ConventionError, ValueError):
    """Base error for convention override validation, policy enforcement, and application."""

    default_code: ClassVar[str] = "CONV_OVR_001"


class InvalidOverrideError(ConventionOverrideError):
    """Raised when an override specification or operation cannot be applied cleanly."""

    default_code: ClassVar[str] = "CONV_OVR_002"


class ConflictingOverrideError(ConventionOverrideError):
    """Raised when two or more overrides conflict at the same scope, field, and priority."""

    default_code: ClassVar[str] = "CONV_OVR_003"


class OverrideNotPermittedError(ConventionOverrideError):
    """Raised when an override is blocked by policy or mandatory convention protection."""

    default_code: ClassVar[str] = "CONV_OVR_004"


class ProtectedConventionFieldError(OverrideNotPermittedError):
    """Raised when an override attempts to modify a protected or immutable field."""

    default_code: ClassVar[str] = "CONV_OVR_005"


class OverrideTargetNotFoundError(ConventionOverrideError):
    """Raised when an override targets a convention or field path that does not exist."""

    default_code: ClassVar[str] = "CONV_OVR_006"


# ---------------------------------------------------------------------------
# 5. Version & Temporal Errors
# ---------------------------------------------------------------------------


class ConventionVersionError(ConventionError, ValueError):
    """Base error for convention versioning, effectivity intervals, and supersession."""

    default_code: ClassVar[str] = "CONV_VER_001"


class InvalidConventionVersionError(ConventionVersionError):
    """Raised when a convention version string or constraint is syntactically invalid."""

    default_code: ClassVar[str] = "CONV_VER_002"


class ConventionVersionNotFoundError(ConventionVersionError):
    """Raised when the requested convention version does not exist in available versions."""

    default_code: ClassVar[str] = "CONV_VER_003"


class IncompatibleConventionVersionError(ConventionVersionError):
    """Raised when a convention version is incompatible with pinned or cross-family constraints."""

    default_code: ClassVar[str] = "CONV_VER_004"


class OverlappingEffectivePeriodError(ConventionVersionError):
    """Raised when two versions of the same convention have overlapping effective periods."""

    default_code: ClassVar[str] = "CONV_VER_005"


class HistoricalConventionUnavailableError(ConventionVersionError):
    """Raised when point-in-time historical convention data is unavailable for ``as_of``."""

    default_code: ClassVar[str] = "CONV_VER_006"


class ConventionSupersessionError(ConventionVersionError):
    """Raised when a convention supersession chain is broken, cyclic, or invalid."""

    default_code: ClassVar[str] = "CONV_VER_007"


# ---------------------------------------------------------------------------
# 6. Serialisation Errors
# ---------------------------------------------------------------------------


class ConventionSerialisationError(ConventionError, ValueError):
    """Base error for encoding, decoding, schema validation, and migration of conventions."""

    default_code: ClassVar[str] = "CONV_SER_001"


class ConventionDeserialisationError(ConventionSerialisationError):
    """Raised when a serialised payload cannot be reconstructed into a valid convention."""

    default_code: ClassVar[str] = "CONV_SER_002"


class UnsupportedConventionTypeError(ConventionSerialisationError):
    """Raised when encountering an unrecognised, disallowed, or non-serialisable type."""

    default_code: ClassVar[str] = "CONV_SER_003"


class UnsupportedSchemaVersionError(ConventionSerialisationError):
    """Raised when a payload declares an unsupported serialisation schema version."""

    default_code: ClassVar[str] = "CONV_SER_004"


class ConventionMigrationError(ConventionSerialisationError):
    """Raised when schema migration fails or no migration path exists between versions."""

    default_code: ClassVar[str] = "CONV_SER_005"


class InvalidConventionPayloadError(ConventionSerialisationError):
    """Raised when a wire payload is malformed, exceeds limits, or fails schema validation."""

    default_code: ClassVar[str] = "CONV_SER_006"


# ---------------------------------------------------------------------------
# 7. Provider Errors
# ---------------------------------------------------------------------------


class ConventionProviderError(ConventionError, ValueError):
    """Base error for external or adapter-backed convention providers."""

    default_code: ClassVar[str] = "CONV_PRV_001"


class ConventionProviderUnavailableError(ConventionProviderError, RuntimeError):
    """Raised on transient/recoverable provider outages, timeouts, or backend unavailability."""

    default_code: ClassVar[str] = "CONV_PRV_002"
    default_recoverable: ClassVar[bool] = True


class ConventionProviderNotFoundError(ConventionProviderError):
    """Raised when a requested provider identifier is not registered."""

    default_code: ClassVar[str] = "CONV_PRV_003"
    default_recoverable: ClassVar[bool] = False


class InvalidProviderResponseError(ConventionProviderError):
    """Raised when a provider returns malformed, inconsistent, or non-compliant convention data."""

    default_code: ClassVar[str] = "CONV_PRV_004"
    default_recoverable: ClassVar[bool] = False


# ---------------------------------------------------------------------------
# 8. Calculation & Dependency Errors
# ---------------------------------------------------------------------------


class ConventionCalculationError(ConventionError, ValueError):
    """Base error for convention-driven calculation, accrual, settlement, and dependency errors."""

    default_code: ClassVar[str] = "CONV_CLC_001"


class InvalidAccrualPeriodError(ConventionCalculationError):
    """Raised when an accrual period is inverted, empty, or incompatible with a convention."""

    default_code: ClassVar[str] = "CONV_CLC_002"


class InvalidDayCountError(ConventionCalculationError):
    """Raised when a day-count calculation or parameter violates day-count rules."""

    default_code: ClassVar[str] = "CONV_CLC_003"


class InvalidSettlementError(ConventionCalculationError):
    """Raised when a settlement calculation or obligation violates contractual settlement rules."""

    default_code: ClassVar[str] = "CONV_CLC_004"


class MissingSettlementInputError(ConventionCalculationError):
    """Raised when required settlement inputs (prices, quantities, FX, or assays) are absent."""

    default_code: ClassVar[str] = "CONV_CLC_005"


class InvalidPricingReferenceError(ConventionCalculationError):
    """Raised when a benchmark, fixing, or pricing reference is invalid or unusable."""

    default_code: ClassVar[str] = "CONV_CLC_006"


class ConventionDependencyError(ConventionCalculationError):
    """Raised when an underlying Units, Calendar, or referenced convention dependency fails."""

    default_code: ClassVar[str] = "CONV_CLC_007"


# ---------------------------------------------------------------------------
# 9. Batch Error Reporting
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchErrorItem:
    """Structured diagnostic record for a single failed item in a batch operation."""

    index: int
    item_id: str | None
    error: ConventionError

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "item_id": self.item_id,
            "error": self.error.to_dict(),
        }


class BatchConventionError(ConventionError):
    """Aggregated structured error raised when one or more items fail in a batch operation."""

    default_code: ClassVar[str] = "CONV_BAT_001"

    def __init__(
        self,
        message: str,
        *,
        items: Iterable[BatchErrorItem] = (),
        total_items: int | None = None,
        code: str | None = None,
        family: Any = None,
        context: Mapping[str, object] | None = None,
    ) -> None:
        self.items: tuple[BatchErrorItem, ...] = tuple(items)
        self.total_items: int | None = total_items
        if any(not isinstance(it, BatchErrorItem) for it in self.items):
            raise TypeError("items must contain BatchErrorItem instances")
        merged_context: dict[str, object] = dict(context or {})
        merged_context["failed_count"] = len(self.items)
        if total_items is not None:
            merged_context["total_items"] = total_items
        super().__init__(
            message,
            code=code,
            family=family,
            context=merged_context,
            recoverable=bool(self.items) and all(it.error.recoverable for it in self.items),
        )

    @property
    def failed_count(self) -> int:
        return len(self.items)

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload["total_items"] = self.total_items
        payload["failed_count"] = self.failed_count
        payload["items"] = [item.to_dict() for item in self.items]
        return payload


class BatchErrorCollector:
    """Explicit collector for batch convention operations (never silently swallows failures)."""

    def __init__(self, *, operation: str = "batch operation", family: Any = None) -> None:
        self.operation = operation
        self.family = _stringify_optional(family)
        self._items: list[BatchErrorItem] = []

    def record(
        self,
        index: int,
        exc: BaseException,
        *,
        item_id: str | None = None,
    ) -> BatchErrorItem:
        if isinstance(exc, ConventionError):
            conv_err = exc
        elif isinstance(exc, (CommodityUnitError, CommodityCalendarError)):
            conv_err = wrap_dependency_error(exc, convention_id=item_id, family=self.family)
        else:
            conv_err = ConventionError(
                str(exc) or type(exc).__name__,
                convention_id=item_id,
                family=self.family,
                cause=exc,
            )
        item = BatchErrorItem(index=index, item_id=item_id, error=conv_err)
        self._items.append(item)
        return item

    @property
    def items(self) -> tuple[BatchErrorItem, ...]:
        return tuple(self._items)

    @property
    def has_errors(self) -> bool:
        return bool(self._items)

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "family": self.family,
            "failed_count": len(self._items),
            "items": [item.to_dict() for item in self._items],
        }

    def raise_if_errors(self, *, total_items: int | None = None) -> None:
        if not self._items:
            return
        raise BatchConventionError(
            f"{self.operation} failed for {len(self._items)} item(s)",
            items=self._items,
            total_items=total_items,
            family=self.family,
        )


# ---------------------------------------------------------------------------
# 10. Interoperability with Units & Calendar Hierarchies
# ---------------------------------------------------------------------------


def wrap_dependency_error(
    exc: BaseException,
    *,
    convention_id: Any = None,
    family: Any = None,
    field: str | None = None,
    context: Mapping[str, object] | None = None,
) -> ConventionDependencyError:
    """Wrap a Commodex Units or Calendar exception into a chained :class:`ConventionDependencyError`."""
    ctx: dict[str, object] = dict(context or {})
    if isinstance(exc, CommodityCalendarError):
        ctx.setdefault("dependency_domain", "calendar")
        ctx.setdefault("dependency_error_code", exc.error_code)
        if exc.calendar_id is not None:
            ctx.setdefault("calendar_id", exc.calendar_id)
        if exc.requested_date is not None:
            ctx.setdefault("requested_date", exc.requested_date)
        if exc.version is not None:
            ctx.setdefault("calendar_version", exc.version)
        msg = exc.message or str(exc)
    elif isinstance(exc, CommodityUnitError):
        ctx.setdefault("dependency_domain", "units")
        ctx.setdefault("dependency_error_type", type(exc).__name__)
        msg = str(exc)
    else:
        ctx.setdefault("dependency_domain", "external")
        ctx.setdefault("dependency_error_type", type(exc).__name__)
        msg = str(exc)
    return ConventionDependencyError(
        msg or f"Dependency failure: {type(exc).__name__}",
        convention_id=convention_id,
        family=family,
        field=field,
        context=ctx,
        cause=exc,
    )


# ---------------------------------------------------------------------------
# 11. Warning Hierarchy (Section 5.3)
# ---------------------------------------------------------------------------


class ConventionWarning(UserWarning):
    """Base warning for non-fatal convention diagnostics (filterable via ``warnings``)."""


class DeprecatedConventionWarning(ConventionWarning):
    """Issued when using a deprecated or superseded convention."""


class ConventionFallbackWarning(ConventionWarning):
    """Issued when resolution or pricing falls back to a secondary convention or benchmark."""


class UnverifiedConventionWarning(ConventionWarning):
    """Issued when relying on a convention without external verification or attestation."""


class SyntheticConventionWarning(ConventionWarning):
    """Issued when using a synthetic, illustrative, or research-only convention."""


class ConventionOverrideWarning(ConventionWarning):
    """Issued when an active override modifies a registered convention definition."""


class ConventionVersionWarning(ConventionWarning):
    """Issued for non-fatal version selection notices (e.g. unpinned latest version)."""


class ConventionPrecisionWarning(ConventionWarning):
    """Issued when rounding, scale adjustment, or truncation may affect precision."""


def emit_convention_warning(
    message: str,
    category: type[ConventionWarning] = ConventionWarning,
    *,
    convention_id: Any = None,
    code: str | None = None,
    stacklevel: int = 2,
) -> None:
    """Emit a filterable warning through Python's standard :mod:`warnings` module."""
    if not (isinstance(category, type) and issubclass(category, ConventionWarning)):
        raise TypeError("category must be a ConventionWarning subclass")
    parts: list[str] = []
    if code:
        parts.append(f"[{code}]")
    conv = _stringify_optional(convention_id)
    if conv:
        parts.append(f"({conv})")
    parts.append(_redact_string(str(message)))
    warnings.warn(" ".join(parts), category=category, stacklevel=stacklevel)


ALL_CONVENTION_EXCEPTIONS: tuple[type[ConventionError], ...] = (
    ConventionError,
    ConventionValidationError,
    InvalidConventionError,
    InvalidConventionParameterError,
    MissingConventionParameterError,
    InvalidConventionContextError,
    IncompatibleConventionError,
    InvalidConventionReferenceError,
    ConventionRegistryError,
    ConventionNotFoundError,
    DuplicateConventionError,
    ConventionAlreadyRegisteredError,
    ConventionFamilyNotFoundError,
    ConventionAliasError,
    ConventionRegistryFrozenError,
    ConventionResolutionError,
    AmbiguousConventionError,
    ConflictingConventionError,
    ConventionNotApplicableError,
    MissingConventionContextError,
    ConventionFallbackError,
    CircularConventionReferenceError,
    ConventionOverrideError,
    InvalidOverrideError,
    ConflictingOverrideError,
    OverrideNotPermittedError,
    ProtectedConventionFieldError,
    OverrideTargetNotFoundError,
    ConventionVersionError,
    InvalidConventionVersionError,
    ConventionVersionNotFoundError,
    IncompatibleConventionVersionError,
    OverlappingEffectivePeriodError,
    HistoricalConventionUnavailableError,
    ConventionSupersessionError,
    ConventionSerialisationError,
    ConventionDeserialisationError,
    UnsupportedConventionTypeError,
    UnsupportedSchemaVersionError,
    ConventionMigrationError,
    InvalidConventionPayloadError,
    ConventionProviderError,
    ConventionProviderUnavailableError,
    ConventionProviderNotFoundError,
    InvalidProviderResponseError,
    ConventionCalculationError,
    InvalidAccrualPeriodError,
    InvalidDayCountError,
    InvalidSettlementError,
    MissingSettlementInputError,
    InvalidPricingReferenceError,
    ConventionDependencyError,
    BatchConventionError,
)

ALL_CONVENTION_WARNINGS: tuple[type[ConventionWarning], ...] = (
    ConventionWarning,
    DeprecatedConventionWarning,
    ConventionFallbackWarning,
    UnverifiedConventionWarning,
    SyntheticConventionWarning,
    ConventionOverrideWarning,
    ConventionVersionWarning,
    ConventionPrecisionWarning,
)
