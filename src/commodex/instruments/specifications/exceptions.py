"""Structured exception and warning hierarchy for Commodex instrument specifications.

Extends Core's :class:`~commodex.core.conventions.exceptions.CommodexError` with
domain-specific specification exceptions, stable machine-readable error codes,
structured diagnostic metadata with confidential-value redaction, a filterable
Python warning hierarchy, batch validation reporting, and Core exception chaining.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from typing import Any, ClassVar
import warnings

from ...core.calendar.exceptions import CommodityCalendarError
from ...core.conventions.exceptions import (
    CommodexError,
    ConventionError,
    REDACTED_VALUE,
    sanitize_context,
)
from ...core.units.exceptions import CommodityUnitError

__all__ = (
    # Constants & helpers
    "ALL_SPECIFICATION_EXCEPTIONS",
    "ALL_SPECIFICATION_WARNINGS",
    "ERROR_CODE_PREFIXES",
    "REDACTED_VALUE",
    "CommodexError",
    "emit_specification_warning",
    "redact_specification_value",
    "sanitize_specification_context",
    "translate_core_error",
    # Batch validation reporting
    "BulkSpecificationError",
    "SpecificationValidationIssue",
    "SpecificationValidationReport",
    # Base exception
    "SpecificationError",
    # Validation
    "SpecificationValidationError",
    "InvalidSpecificationError",
    "MissingSpecificationFieldError",
    "InvalidSpecificationFieldError",
    "IncompatibleSpecificationError",
    "InvalidSpecificationReferenceError",
    "IncompleteSpecificationError",
    # Identifiers
    "SpecificationIdentifierError",
    "InvalidIdentifierError",
    "UnknownIdentifierError",
    "AmbiguousIdentifierError",
    "IdentifierCollisionError",
    "InvalidNamespaceError",
    "AliasConflictError",
    # Classification
    "SpecificationClassificationError",
    "UnknownCommodityError",
    "UnsupportedCommodityError",
    "UnsupportedInstrumentTypeError",
    "InvalidClassificationError",
    "IncompatibleClassificationError",
    # Quotation
    "QuotationSpecificationError",
    "InvalidTickSizeError",
    "InvalidTickTableError",
    "InvalidTickGridError",
    "OffTickPriceError",
    "InvalidQuotationUnitError",
    "InvalidQuotationBasisError",
    "InvalidPriceScaleError",
    "InvalidPriceBoundError",
    "InvalidSpreadQuotationError",
    # Quantity
    "QuantitySpecificationError",
    "InvalidLotSizeError",
    "InvalidContractSizeError",
    "InvalidContractMultiplierError",
    "InvalidTradeSizeError",
    "InvalidQuantityIncrementError",
    "InvalidQuantityProfileError",
    "InvalidQuantityToleranceError",
    "QuantityOutsideToleranceError",
    "IncompatibleQuantityUnitError",
    # Delivery
    "DeliverySpecificationError",
    "UnknownDeliveryPointError",
    "IneligibleDeliveryPointError",
    "InvalidDeliveryMechanismError",
    "InvalidDeliveryPeriodError",
    "InvalidDeliveryProfileError",
    "InvalidDeliverySubstitutionError",
    "MissingDeliverySpecificationError",
    "IncompatibleDeliverySpecificationError",
    # Quality
    "QualitySpecificationError",
    "UnknownGradeError",
    "IneligibleGradeError",
    "InvalidQualityAttributeError",
    "InvalidQualityLimitError",
    "InvalidMeasurementBasisError",
    "MissingAssayError",
    "InvalidGradeSubstitutionError",
    "InvalidQualityAdjustmentError",
    "IncompatibleGradeError",
    # Settlement
    "SettlementSpecificationError",
    "InvalidSettlementMethodError",
    "MissingSettlementReferenceError",
    "InvalidSettlementCurrencyError",
    "InvalidSettlementQuantityError",
    "InvalidSettlementElectionError",
    "IncompatibleSettlementMethodError",
    "MissingSettlementSpecificationError",
    # Lifecycle
    "LifecycleSpecificationError",
    "InvalidContractCycleError",
    "InvalidContractTenorError",
    "InvalidPromptSpecificationError",
    "InvalidExpirySpecificationError",
    "InvalidListingSpecificationError",
    "InvalidNoticeSpecificationError",
    "InvalidExerciseSpecificationError",
    "InvalidLifecycleSequenceError",
    "MissingLifecycleReferenceError",
    # Trading
    "TradingSpecificationError",
    "InvalidTradingVenueError",
    "InvalidTradingSessionError",
    "UnsupportedOrderTypeError",
    "InvalidOrderQuantityError",
    "InvalidTradingRestrictionError",
    "InstrumentNotTradeableError",
    "InvalidClearingSpecificationError",
    # Underlying
    "UnderlyingSpecificationError",
    "MissingUnderlyingError",
    "UnknownUnderlyingError",
    "InvalidUnderlyingTypeError",
    "IncompatibleUnderlyingError",
    "InvalidUnderlyingSelectionError",
    "CircularUnderlyingReferenceError",
    "InvalidBasketSpecificationError",
    # Pricing
    "PricingSpecificationError",
    "InvalidPricingMethodError",
    "InvalidPricingFormulaError",
    "InvalidPricingPeriodError",
    "InvalidBenchmarkReferenceError",
    "InvalidDifferentialSpecificationError",
    "InvalidAveragingSpecificationError",
    "InvalidPricingFallbackError",
    # Currency
    "CurrencySpecificationError",
    "InvalidCurrencyRoleError",
    "IncompatibleCurrencyError",
    "MissingCurrencySpecificationError",
    "MissingFXConventionError",
    # Contractual
    "ContractualSpecificationError",
    "InvalidContractualTermError",
    "InvalidContractualOptionalityError",
    "InvalidCapacitySpecificationError",
    "InvalidStorageSpecificationError",
    "InvalidSwingSpecificationError",
    "IncompatibleContractualTermsError",
    # Regulatory
    "RegulatorySpecificationError",
    "InvalidRegulatoryReferenceError",
    "InvalidJurisdictionError",
    "InvalidEligibilitySpecificationError",
    # Registry
    "SpecificationRegistryError",
    "SpecificationNotFoundError",
    "DuplicateSpecificationError",
    "ProductNotFoundError",
    "InstrumentNotFoundError",
    "SpecificationRegistryFrozenError",
    # Resolution
    "SpecificationResolutionError",
    "AmbiguousSpecificationError",
    "ConflictingSpecificationError",
    "MissingSpecificationContextError",
    "SpecificationNotApplicableError",
    "SpecificationFallbackError",
    "CircularSpecificationReferenceError",
    # Composition
    "SpecificationCompositionError",
    "IncompatibleProfileError",
    "MissingSpecificationComponentError",
    "ConflictingSpecificationComponentError",
    "InvalidCompositionError",
    # Overrides
    "SpecificationOverrideError",
    "InvalidSpecificationOverrideError",
    "ConflictingSpecificationOverrideError",
    "ProtectedSpecificationFieldError",
    "SpecificationOverrideNotPermittedError",
    # Versioning
    "SpecificationVersionError",
    "InvalidSpecificationVersionError",
    "SpecificationVersionNotFoundError",
    "OverlappingSpecificationVersionError",
    "HistoricalSpecificationUnavailableError",
    "SpecificationSupersessionError",
    # Serialisation
    "SpecificationSerialisationError",
    "SpecificationDeserialisationError",
    "UnsupportedSpecificationSchemaError",
    "SpecificationMigrationError",
    "InvalidSpecificationPayloadError",
    # Providers
    "SpecificationProviderError",
    "SpecificationProviderUnavailableError",
    "SpecificationProviderNotFoundError",
    "UnsupportedProviderCapabilityError",
    "InvalidSpecificationProviderResponseError",
    # Dependencies
    "SpecificationDependencyError",
    "MissingCalendarReferenceError",
    "MissingConventionReferenceError",
    "MissingUnitReferenceError",
    "MissingBenchmarkReferenceError",
    "IncompatibleDependencyVersionError",
    # Warnings
    "SpecificationWarning",
    "DeprecatedSpecificationWarning",
    "SyntheticSpecificationWarning",
    "UnverifiedSpecificationWarning",
    "SpecificationFallbackWarning",
    "SpecificationOverrideWarning",
    "SpecificationVersionWarning",
    "SpecificationPrecisionWarning",
    "SpecificationCompatibilityWarning",
    "IncompleteSpecificationWarning",
    "IdentifierDeprecationWarning",
    "ProviderFallbackWarning",
    "SpecificationMigrationWarning",
)

# ---------------------------------------------------------------------------
# Stable error code prefixes (Section 1.3)
# ---------------------------------------------------------------------------

ERROR_CODE_PREFIXES: dict[str, str] = {
    "validation": "SPEC_VAL_",
    "identifiers": "SPEC_ID_",
    "classification": "SPEC_CLASS_",
    "quotation": "SPEC_QUOTE_",
    "quantity": "SPEC_QTY_",
    "delivery": "SPEC_DEL_",
    "quality": "SPEC_QUAL_",
    "settlement": "SPEC_SETTLE_",
    "lifecycle": "SPEC_LIFE_",
    "trading": "SPEC_TRADE_",
    "underlying": "SPEC_UNDER_",
    "pricing": "SPEC_PRICE_",
    "currency": "SPEC_CCY_",
    "contractual": "SPEC_CONTRACT_",
    "regulatory": "SPEC_REGULATORY_",
    "registry": "SPEC_REG_",
    "resolution": "SPEC_RES_",
    "composition": "SPEC_COMP_",
    "overrides": "SPEC_OVR_",
    "versioning": "SPEC_VER_",
    "serialisation": "SPEC_SER_",
    "providers": "SPEC_PROV_",
    "dependencies": "SPEC_DEP_",
}

_SENSITIVE_FIELD_MARKERS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "bearer",
    "credential",
    "private_key",
    "client_secret",
    "access_key",
    "confidential",
    "nda",
    "dsn",
    "connection_string",
    "cookie",
    "auth_header",
)


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        value = value.value
    text = str(value).strip()
    return text or None


def _normalise_field_path(field_path: str | Iterable[str] | None) -> tuple[str, ...]:
    if field_path is None:
        return ()
    if isinstance(field_path, str):
        cleaned = field_path.strip()
        if not cleaned:
            return ()
        return tuple(part.strip() for part in cleaned.split(".") if part.strip())
    return tuple(str(part).strip() for part in field_path if str(part).strip())


def _is_sensitive_field(field_path: tuple[str, ...]) -> bool:
    if not field_path:
        return False
    joined = ".".join(field_path).lower()
    return any(marker in joined for marker in _SENSITIVE_FIELD_MARKERS)


def _safe_scalar(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, Fraction):
        return f"{value.numerator}/{value.denominator}"
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return sanitize_specification_context(value)
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_safe_scalar(item) for item in value]
    return str(value)


def sanitize_specification_context(
    context: Mapping[str, object] | None,
) -> dict[str, Any]:
    """Return a sanitized copy of diagnostic context with credentials/secrets redacted."""
    if not context:
        return {}
    return dict(sanitize_context(context))


def redact_specification_value(
    field_path: str | Iterable[str] | None,
    value: Any,
) -> Any:
    """Redact ``value`` if ``field_path`` references confidential/credential data."""
    if value is None:
        return None
    path = _normalise_field_path(field_path)
    if _is_sensitive_field(path):
        return REDACTED_VALUE
    if isinstance(value, Mapping):
        return sanitize_specification_context(value)
    if isinstance(value, str):
        probe = sanitize_context({"value": value})["value"]
        return probe
    return value


# ---------------------------------------------------------------------------
# Base specification exception (Section 1.2)
# ---------------------------------------------------------------------------


class SpecificationError(CommodexError):
    """Base exception for all Commodex instrument specification errors.

    Exposes stable machine-readable error codes, structured specification
    identity/field diagnostics, sanitized context metadata, and retryability.
    """

    default_code: ClassVar[str] = "SPEC_ERROR"
    default_retryable: ClassVar[bool] = False

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        specification_id: Any = None,
        product_id: Any = None,
        instrument_id: Any = None,
        commodity_id: Any = None,
        field_path: str | Iterable[str] = (),
        expected: Any = None,
        actual: Any = None,
        provider_id: Any = None,
        version: Any = None,
        context: Mapping[str, object] | None = None,
        retryable: bool | None = None,
        issues: Iterable[Any] = (),
        cause: BaseException | None = None,
    ) -> None:
        self.message: str = str(message)
        self.code: str = (code.strip() if isinstance(code, str) and code.strip() else self.default_code)
        self.specification_id: str | None = _opt_str(specification_id)
        self.product_id: str | None = _opt_str(product_id)
        self.instrument_id: str | None = _opt_str(instrument_id)
        self.commodity_id: str | None = _opt_str(commodity_id)
        self.field_path: tuple[str, ...] = _normalise_field_path(field_path)
        self.expected: Any = redact_specification_value(self.field_path, expected)
        self.actual: Any = redact_specification_value(self.field_path, actual)
        self.provider_id: str | None = _opt_str(provider_id)
        self.version: str | None = _opt_str(version)
        self.context: dict[str, Any] = sanitize_specification_context(context)
        self.retryable: bool = self.default_retryable if retryable is None else bool(retryable)
        self.issues: tuple[Any, ...] = tuple(issues)
        super().__init__(self.message)
        if cause is not None and self.__cause__ is None:
            self.__cause__ = cause

    @property
    def dotted_field_path(self) -> str:
        return ".".join(self.field_path)

    def to_dict(self) -> dict[str, Any]:
        """Serialise exception metadata into a JSON-safe diagnostic dictionary."""
        return {
            "error_type": type(self).__name__,
            "code": self.code,
            "message": self.message,
            "specification_id": self.specification_id,
            "product_id": self.product_id,
            "instrument_id": self.instrument_id,
            "commodity_id": self.commodity_id,
            "field_path": list(self.field_path),
            "expected": _safe_scalar(self.expected),
            "actual": _safe_scalar(self.actual),
            "provider_id": self.provider_id,
            "version": self.version,
            "context": {k: _safe_scalar(v) for k, v in self.context.items()},
            "retryable": self.retryable,
        }


# ---------------------------------------------------------------------------
# 1.1 Validation exceptions (SPEC_VAL_*)
# ---------------------------------------------------------------------------


class SpecificationValidationError(SpecificationError, ValueError):
    """Raised when one or more instrument specifications fail validation."""

    default_code: ClassVar[str] = "SPEC_VAL_ERROR"

    def __init__(
        self,
        message: str,
        issues: Iterable[Any] = (),
        **kwargs: Any,
    ) -> None:
        super().__init__(message, issues=issues, **kwargs)


class InvalidSpecificationError(SpecificationValidationError):
    default_code: ClassVar[str] = "SPEC_VAL_INVALID"


class MissingSpecificationFieldError(SpecificationValidationError):
    default_code: ClassVar[str] = "SPEC_VAL_MISSING_FIELD"


class InvalidSpecificationFieldError(SpecificationValidationError):
    default_code: ClassVar[str] = "SPEC_VAL_INVALID_FIELD"


class IncompatibleSpecificationError(SpecificationValidationError):
    default_code: ClassVar[str] = "SPEC_VAL_INCOMPATIBLE"


class InvalidSpecificationReferenceError(SpecificationValidationError):
    default_code: ClassVar[str] = "SPEC_VAL_INVALID_REFERENCE"


class IncompleteSpecificationError(SpecificationValidationError):
    default_code: ClassVar[str] = "SPEC_VAL_INCOMPLETE"


# ---------------------------------------------------------------------------
# Identifiers exceptions (SPEC_ID_*)
# ---------------------------------------------------------------------------


class SpecificationIdentifierError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_ID_ERROR"


class InvalidIdentifierError(SpecificationIdentifierError, ValueError):
    default_code: ClassVar[str] = "SPEC_ID_INVALID"


class UnknownIdentifierError(SpecificationIdentifierError, LookupError):
    default_code: ClassVar[str] = "SPEC_ID_UNKNOWN"


class AmbiguousIdentifierError(SpecificationIdentifierError, LookupError):
    """More than one identity or target symbol matches the supplied filters."""

    default_code: ClassVar[str] = "SPEC_ID_AMBIGUOUS"


class IdentifierCollisionError(SpecificationIdentifierError, ValueError):
    """The same qualified symbol has overlapping assignments."""

    default_code: ClassVar[str] = "SPEC_ID_COLLISION"


class InvalidNamespaceError(SpecificationIdentifierError, ValueError):
    default_code: ClassVar[str] = "SPEC_ID_INVALID_NAMESPACE"


class AliasConflictError(SpecificationIdentifierError, ValueError):
    default_code: ClassVar[str] = "SPEC_ID_ALIAS_CONFLICT"


# ---------------------------------------------------------------------------
# Classification exceptions (SPEC_CLASS_*)
# ---------------------------------------------------------------------------


class SpecificationClassificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_CLASS_ERROR"


class UnknownCommodityError(SpecificationClassificationError, LookupError):
    default_code: ClassVar[str] = "SPEC_CLASS_UNKNOWN_COMMODITY"


class UnsupportedCommodityError(SpecificationClassificationError):
    default_code: ClassVar[str] = "SPEC_CLASS_UNSUPPORTED_COMMODITY"


class UnsupportedInstrumentTypeError(SpecificationClassificationError):
    default_code: ClassVar[str] = "SPEC_CLASS_UNSUPPORTED_INSTRUMENT"


class InvalidClassificationError(SpecificationClassificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CLASS_INVALID"


class IncompatibleClassificationError(SpecificationClassificationError):
    default_code: ClassVar[str] = "SPEC_CLASS_INCOMPATIBLE"


# ---------------------------------------------------------------------------
# Quotation exceptions (SPEC_QUOTE_*)
# ---------------------------------------------------------------------------


class QuotationSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_QUOTE_ERROR"


class InvalidTickSizeError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_TICK"


class InvalidTickTableError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_TICK_TABLE"


class InvalidTickGridError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_TICK_GRID"


class OffTickPriceError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_OFF_GRID"


class InvalidQuotationUnitError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_UNIT"


class InvalidQuotationBasisError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_BASIS"


class InvalidPriceScaleError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_SCALE"


class InvalidPriceBoundError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_BOUND"


class InvalidSpreadQuotationError(QuotationSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUOTE_INVALID_SPREAD"


# ---------------------------------------------------------------------------
# Quantity exceptions (SPEC_QTY_*)
# ---------------------------------------------------------------------------


class QuantitySpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_QTY_ERROR"


class InvalidLotSizeError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_LOT_SIZE"


class InvalidContractSizeError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_CONTRACT_SIZE"


class InvalidContractMultiplierError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_MULTIPLIER"


class InvalidTradeSizeError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_TRADE_SIZE"


class InvalidQuantityIncrementError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_INCREMENT"


class InvalidQuantityProfileError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_PROFILE"


class InvalidQuantityToleranceError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INVALID_TOLERANCE"


class QuantityOutsideToleranceError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_OUTSIDE_TOLERANCE"


class IncompatibleQuantityUnitError(QuantitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QTY_INCOMPATIBLE_UNIT"


# ---------------------------------------------------------------------------
# Delivery exceptions (SPEC_DEL_*)
# ---------------------------------------------------------------------------


class DeliverySpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_DEL_ERROR"


class UnknownDeliveryPointError(DeliverySpecificationError, LookupError):
    default_code: ClassVar[str] = "SPEC_DEL_UNKNOWN_POINT"


class IneligibleDeliveryPointError(DeliverySpecificationError):
    default_code: ClassVar[str] = "SPEC_DEL_INELIGIBLE_POINT"


class InvalidDeliveryMechanismError(DeliverySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_DEL_INVALID_MECHANISM"


class InvalidDeliveryPeriodError(DeliverySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_DEL_INVALID_PERIOD"


class InvalidDeliveryProfileError(DeliverySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_DEL_INVALID_PROFILE"


class InvalidDeliverySubstitutionError(DeliverySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_DEL_INVALID_SUBSTITUTION"


class MissingDeliverySpecificationError(DeliverySpecificationError):
    default_code: ClassVar[str] = "SPEC_DEL_MISSING"


class IncompatibleDeliverySpecificationError(DeliverySpecificationError):
    default_code: ClassVar[str] = "SPEC_DEL_INCOMPATIBLE"


# ---------------------------------------------------------------------------
# Quality exceptions (SPEC_QUAL_*)
# ---------------------------------------------------------------------------


class QualitySpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_QUAL_ERROR"


class UnknownGradeError(QualitySpecificationError, LookupError):
    default_code: ClassVar[str] = "SPEC_QUAL_UNKNOWN_GRADE"


class IneligibleGradeError(QualitySpecificationError):
    default_code: ClassVar[str] = "SPEC_QUAL_INELIGIBLE_GRADE"


class InvalidQualityAttributeError(QualitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUAL_INVALID_ATTRIBUTE"


class InvalidQualityLimitError(QualitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUAL_INVALID_LIMIT"


class InvalidMeasurementBasisError(QualitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUAL_INVALID_BASIS"


class MissingAssayError(QualitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUAL_MISSING_ASSAY"


class InvalidGradeSubstitutionError(QualitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUAL_INVALID_SUBSTITUTION"


class InvalidQualityAdjustmentError(QualitySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_QUAL_INVALID_ADJUSTMENT"


class IncompatibleGradeError(QualitySpecificationError):
    default_code: ClassVar[str] = "SPEC_QUAL_INCOMPATIBLE_GRADE"


# ---------------------------------------------------------------------------
# Settlement exceptions (SPEC_SETTLE_*)
# ---------------------------------------------------------------------------


class SettlementSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_SETTLE_ERROR"


class InvalidSettlementMethodError(SettlementSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SETTLE_INVALID_METHOD"


class MissingSettlementReferenceError(SettlementSpecificationError):
    default_code: ClassVar[str] = "SPEC_SETTLE_MISSING_REFERENCE"


class InvalidSettlementCurrencyError(SettlementSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SETTLE_INVALID_CURRENCY"


class InvalidSettlementQuantityError(SettlementSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SETTLE_INVALID_QUANTITY"


class InvalidSettlementElectionError(SettlementSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SETTLE_INVALID_ELECTION"


class IncompatibleSettlementMethodError(SettlementSpecificationError):
    default_code: ClassVar[str] = "SPEC_SETTLE_INCOMPATIBLE_METHOD"


class MissingSettlementSpecificationError(SettlementSpecificationError):
    default_code: ClassVar[str] = "SPEC_SETTLE_MISSING"


# ---------------------------------------------------------------------------
# Lifecycle exceptions (SPEC_LIFE_*)
# ---------------------------------------------------------------------------


class LifecycleSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_LIFE_ERROR"


class InvalidContractCycleError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_CYCLE"


class InvalidContractTenorError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_TENOR"


class InvalidPromptSpecificationError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_PROMPT"


class InvalidExpirySpecificationError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_EXPIRY"


class InvalidListingSpecificationError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_LISTING"


class InvalidNoticeSpecificationError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_NOTICE"


class InvalidExerciseSpecificationError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_EXERCISE"


class InvalidLifecycleSequenceError(LifecycleSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_LIFE_INVALID_SEQUENCE"


class MissingLifecycleReferenceError(LifecycleSpecificationError):
    default_code: ClassVar[str] = "SPEC_LIFE_MISSING_REFERENCE"


# ---------------------------------------------------------------------------
# Trading exceptions (SPEC_TRADE_*)
# ---------------------------------------------------------------------------


class TradingSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_TRADE_ERROR"


class InvalidTradingVenueError(TradingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_TRADE_INVALID_VENUE"


class InvalidTradingSessionError(TradingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_TRADE_INVALID_SESSION"


class UnsupportedOrderTypeError(TradingSpecificationError):
    default_code: ClassVar[str] = "SPEC_TRADE_UNSUPPORTED_ORDER_TYPE"


class InvalidOrderQuantityError(TradingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_TRADE_INVALID_ORDER_QTY"


class InvalidTradingRestrictionError(TradingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_TRADE_INVALID_RESTRICTION"


class InstrumentNotTradeableError(TradingSpecificationError):
    default_code: ClassVar[str] = "SPEC_TRADE_NOT_TRADEABLE"


class InvalidClearingSpecificationError(TradingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_TRADE_INVALID_CLEARING"


# ---------------------------------------------------------------------------
# Underlying exceptions (SPEC_UNDER_*)
# ---------------------------------------------------------------------------


class UnderlyingSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_UNDER_ERROR"


class MissingUnderlyingError(UnderlyingSpecificationError):
    default_code: ClassVar[str] = "SPEC_UNDER_MISSING"


class UnknownUnderlyingError(UnderlyingSpecificationError, LookupError):
    default_code: ClassVar[str] = "SPEC_UNDER_UNKNOWN"


class InvalidUnderlyingTypeError(UnderlyingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_UNDER_INVALID_TYPE"


class IncompatibleUnderlyingError(UnderlyingSpecificationError):
    default_code: ClassVar[str] = "SPEC_UNDER_INCOMPATIBLE"


class InvalidUnderlyingSelectionError(UnderlyingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_UNDER_INVALID_SELECTION"


class CircularUnderlyingReferenceError(UnderlyingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_UNDER_CIRCULAR_REFERENCE"


class InvalidBasketSpecificationError(UnderlyingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_UNDER_INVALID_BASKET"


# ---------------------------------------------------------------------------
# Pricing exceptions (SPEC_PRICE_*)
# ---------------------------------------------------------------------------


class PricingSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_PRICE_ERROR"


class InvalidPricingMethodError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_METHOD"


class InvalidPricingFormulaError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_FORMULA"


class InvalidPricingPeriodError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_PERIOD"


class InvalidBenchmarkReferenceError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_BENCHMARK"


class InvalidDifferentialSpecificationError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_DIFFERENTIAL"


class InvalidAveragingSpecificationError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_AVERAGING"


class InvalidPricingFallbackError(PricingSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_PRICE_INVALID_FALLBACK"


# ---------------------------------------------------------------------------
# Currency exceptions (SPEC_CCY_*)
# ---------------------------------------------------------------------------


class CurrencySpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_CCY_ERROR"


class InvalidCurrencyRoleError(CurrencySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CCY_INVALID_ROLE"


class IncompatibleCurrencyError(CurrencySpecificationError):
    default_code: ClassVar[str] = "SPEC_CCY_INCOMPATIBLE"


class MissingCurrencySpecificationError(CurrencySpecificationError):
    default_code: ClassVar[str] = "SPEC_CCY_MISSING"


class MissingFXConventionError(CurrencySpecificationError):
    default_code: ClassVar[str] = "SPEC_CCY_MISSING_FX"


# ---------------------------------------------------------------------------
# Contractual exceptions (SPEC_CONTRACT_*)
# ---------------------------------------------------------------------------


class ContractualSpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_ERROR"


class InvalidContractualTermError(ContractualSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_INVALID_TERM"


class InvalidContractualOptionalityError(ContractualSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_INVALID_OPTIONALITY"


class InvalidCapacitySpecificationError(ContractualSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_INVALID_CAPACITY"


class InvalidStorageSpecificationError(ContractualSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_INVALID_STORAGE"


class InvalidSwingSpecificationError(ContractualSpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_INVALID_SWING"


class IncompatibleContractualTermsError(ContractualSpecificationError):
    default_code: ClassVar[str] = "SPEC_CONTRACT_INCOMPATIBLE_TERMS"


# ---------------------------------------------------------------------------
# Regulatory exceptions (SPEC_REGULATORY_*)
# ---------------------------------------------------------------------------


class RegulatorySpecificationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_REGULATORY_ERROR"


class InvalidRegulatoryReferenceError(RegulatorySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_REGULATORY_INVALID_REF"


class InvalidJurisdictionError(RegulatorySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_REGULATORY_INVALID_JURISDICTION"


class InvalidEligibilitySpecificationError(RegulatorySpecificationError, ValueError):
    default_code: ClassVar[str] = "SPEC_REGULATORY_INVALID_ELIGIBILITY"


# ---------------------------------------------------------------------------
# Registry exceptions (SPEC_REG_*)
# ---------------------------------------------------------------------------


class SpecificationRegistryError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_REG_ERROR"


class SpecificationNotFoundError(SpecificationRegistryError, LookupError):
    default_code: ClassVar[str] = "SPEC_REG_NOT_FOUND"


class DuplicateSpecificationError(SpecificationRegistryError, ValueError):
    default_code: ClassVar[str] = "SPEC_REG_DUPLICATE"


class ProductNotFoundError(SpecificationRegistryError, LookupError):
    default_code: ClassVar[str] = "SPEC_REG_PRODUCT_NOT_FOUND"


class InstrumentNotFoundError(SpecificationRegistryError, LookupError):
    default_code: ClassVar[str] = "SPEC_REG_INSTRUMENT_NOT_FOUND"


class SpecificationRegistryFrozenError(SpecificationRegistryError, RuntimeError):
    default_code: ClassVar[str] = "SPEC_REG_FROZEN"


# ---------------------------------------------------------------------------
# Resolution exceptions (SPEC_RES_*)
# ---------------------------------------------------------------------------


class SpecificationResolutionError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_RES_ERROR"


class AmbiguousSpecificationError(SpecificationResolutionError):
    default_code: ClassVar[str] = "SPEC_RES_AMBIGUOUS"


class ConflictingSpecificationError(SpecificationResolutionError):
    default_code: ClassVar[str] = "SPEC_RES_CONFLICT"


class MissingSpecificationContextError(SpecificationResolutionError):
    default_code: ClassVar[str] = "SPEC_RES_MISSING_CONTEXT"


class SpecificationNotApplicableError(SpecificationResolutionError):
    default_code: ClassVar[str] = "SPEC_RES_NOT_APPLICABLE"


class SpecificationFallbackError(SpecificationResolutionError):
    default_code: ClassVar[str] = "SPEC_RES_FALLBACK_FAILED"


class CircularSpecificationReferenceError(SpecificationResolutionError, ValueError):
    default_code: ClassVar[str] = "SPEC_RES_CIRCULAR_REFERENCE"


# ---------------------------------------------------------------------------
# Composition exceptions (SPEC_COMP_*)
# ---------------------------------------------------------------------------


class SpecificationCompositionError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_COMP_ERROR"


class IncompatibleProfileError(SpecificationCompositionError):
    default_code: ClassVar[str] = "SPEC_COMP_INCOMPATIBLE_PROFILE"


class MissingSpecificationComponentError(SpecificationCompositionError):
    default_code: ClassVar[str] = "SPEC_COMP_MISSING_COMPONENT"


class ConflictingSpecificationComponentError(SpecificationCompositionError):
    default_code: ClassVar[str] = "SPEC_COMP_CONFLICTING_COMPONENT"


class InvalidCompositionError(SpecificationCompositionError, ValueError):
    default_code: ClassVar[str] = "SPEC_COMP_INVALID"


# ---------------------------------------------------------------------------
# Override exceptions (SPEC_OVR_*)
# ---------------------------------------------------------------------------


class SpecificationOverrideError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_OVR_ERROR"


class InvalidSpecificationOverrideError(SpecificationOverrideError, ValueError):
    default_code: ClassVar[str] = "SPEC_OVR_INVALID"


class ConflictingSpecificationOverrideError(SpecificationOverrideError):
    default_code: ClassVar[str] = "SPEC_OVR_CONFLICT"


class ProtectedSpecificationFieldError(SpecificationOverrideError):
    default_code: ClassVar[str] = "SPEC_OVR_PROTECTED_FIELD"


class SpecificationOverrideNotPermittedError(SpecificationOverrideError):
    default_code: ClassVar[str] = "SPEC_OVR_NOT_PERMITTED"


# ---------------------------------------------------------------------------
# Versioning exceptions (SPEC_VER_*)
# ---------------------------------------------------------------------------


class SpecificationVersionError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_VER_ERROR"


class InvalidSpecificationVersionError(SpecificationVersionError, ValueError):
    default_code: ClassVar[str] = "SPEC_VER_INVALID"


class SpecificationVersionNotFoundError(SpecificationVersionError, LookupError):
    default_code: ClassVar[str] = "SPEC_VER_NOT_FOUND"


class OverlappingSpecificationVersionError(SpecificationVersionError, ValueError):
    default_code: ClassVar[str] = "SPEC_VER_OVERLAP"


class HistoricalSpecificationUnavailableError(SpecificationVersionError, LookupError):
    default_code: ClassVar[str] = "SPEC_VER_HISTORICAL_UNAVAILABLE"


class SpecificationSupersessionError(SpecificationVersionError):
    default_code: ClassVar[str] = "SPEC_VER_SUPERSESSION"


# ---------------------------------------------------------------------------
# Serialisation exceptions (SPEC_SER_*)
# ---------------------------------------------------------------------------


class SpecificationSerialisationError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_SER_ERROR"


class SpecificationDeserialisationError(SpecificationSerialisationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SER_DESERIALISE"


class UnsupportedSpecificationSchemaError(SpecificationSerialisationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SER_UNSUPPORTED_SCHEMA"


class SpecificationMigrationError(SpecificationSerialisationError):
    default_code: ClassVar[str] = "SPEC_SER_MIGRATION"


class InvalidSpecificationPayloadError(SpecificationSerialisationError, ValueError):
    default_code: ClassVar[str] = "SPEC_SER_INVALID_PAYLOAD"


# ---------------------------------------------------------------------------
# Provider exceptions (SPEC_PROV_*)
# ---------------------------------------------------------------------------


class SpecificationProviderError(SpecificationError):
    default_code: ClassVar[str] = "SPEC_PROV_ERROR"


class SpecificationProviderUnavailableError(SpecificationProviderError):
    """Raised when an external specification provider is temporarily unreachable."""

    default_code: ClassVar[str] = "SPEC_PROV_UNAVAILABLE"
    default_retryable: ClassVar[bool] = True


class SpecificationProviderNotFoundError(SpecificationProviderError, LookupError):
    default_code: ClassVar[str] = "SPEC_PROV_NOT_FOUND"


class UnsupportedProviderCapabilityError(SpecificationProviderError):
    default_code: ClassVar[str] = "SPEC_PROV_UNSUPPORTED_CAPABILITY"


class InvalidSpecificationProviderResponseError(SpecificationProviderError):
    default_code: ClassVar[str] = "SPEC_PROV_INVALID_RESPONSE"


# ---------------------------------------------------------------------------
# Dependency exceptions (SPEC_DEP_*)
# ---------------------------------------------------------------------------


class SpecificationDependencyError(SpecificationError, ValueError):
    """Raised when an externally required calendar, convention, unit, or benchmark is missing."""

    default_code: ClassVar[str] = "SPEC_DEP_ERROR"

    def __init__(
        self,
        message: str,
        issues: Iterable[Any] = (),
        **kwargs: Any,
    ) -> None:
        super().__init__(message, issues=issues, **kwargs)


class MissingCalendarReferenceError(SpecificationDependencyError):
    default_code: ClassVar[str] = "SPEC_DEP_MISSING_CALENDAR"


class MissingConventionReferenceError(SpecificationDependencyError):
    default_code: ClassVar[str] = "SPEC_DEP_MISSING_CONVENTION"


class MissingUnitReferenceError(SpecificationDependencyError):
    default_code: ClassVar[str] = "SPEC_DEP_MISSING_UNIT"


class MissingBenchmarkReferenceError(SpecificationDependencyError):
    default_code: ClassVar[str] = "SPEC_DEP_MISSING_BENCHMARK"


class IncompatibleDependencyVersionError(SpecificationDependencyError):
    default_code: ClassVar[str] = "SPEC_DEP_INCOMPATIBLE_VERSION"


# ---------------------------------------------------------------------------
# Warnings hierarchy (Section 1.4)
# ---------------------------------------------------------------------------


class SpecificationWarning(UserWarning):
    """Base warning for non-fatal instrument specification diagnostics."""


class DeprecatedSpecificationWarning(SpecificationWarning):
    """Specification or version is deprecated."""


class SyntheticSpecificationWarning(SpecificationWarning):
    """Specification is synthetic or illustrative rather than verified commercial data."""


class UnverifiedSpecificationWarning(SpecificationWarning):
    """Specification provenance has not been externally verified."""


class SpecificationFallbackWarning(SpecificationWarning):
    """Fallback specification or rule was used during resolution."""


class SpecificationOverrideWarning(SpecificationWarning):
    """Explicit override modified a registered specification."""


class SpecificationVersionWarning(SpecificationWarning):
    """Version selection resolved to a non-latest or compatibility version."""


class SpecificationPrecisionWarning(SpecificationWarning):
    """Precision or rounding sensitivity detected in specification parameters."""


class SpecificationCompatibilityWarning(SpecificationWarning):
    """Minor compatibility caveat between specification components or dependencies."""


class IncompleteSpecificationWarning(SpecificationWarning):
    """Optional specification metadata or non-mandatory fields are omitted."""


class IdentifierDeprecationWarning(SpecificationWarning):
    """Deprecated alias or external product identifier was used."""


class ProviderFallbackWarning(SpecificationWarning):
    """Secondary specification provider was consulted after primary fallback."""


class SpecificationMigrationWarning(SpecificationWarning):
    """Specification payload was migrated from an older serialisation schema."""


def emit_specification_warning(
    message: str,
    category: type[SpecificationWarning] = SpecificationWarning,
    *,
    stacklevel: int = 2,
) -> None:
    """Emit a filterable Python warning rooted at :class:`SpecificationWarning`."""
    if not (isinstance(category, type) and issubclass(category, SpecificationWarning)):
        raise TypeError("category must be a SpecificationWarning subclass")
    warnings.warn(message, category=category, stacklevel=stacklevel)


# ---------------------------------------------------------------------------
# Batch validation issue, report & error (Section 1.5)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SpecificationValidationIssue:
    """Structured diagnostic issue for single or bulk specification validation."""

    error_code: str
    message: str
    severity: str = "error"
    record_id: str | None = None
    record_index: int | None = None
    specification_id: str | None = None
    field_path: tuple[str, ...] = ()
    expected: Any = None
    actual: Any = None

    def __post_init__(self) -> None:
        path = _normalise_field_path(self.field_path)
        object.__setattr__(self, "error_code", str(self.error_code).strip() or "SPEC_VAL_ERROR")
        object.__setattr__(self, "message", str(self.message))
        object.__setattr__(self, "severity", str(self.severity).strip().lower() or "error")
        object.__setattr__(self, "record_id", _opt_str(self.record_id))
        object.__setattr__(self, "specification_id", _opt_str(self.specification_id))
        object.__setattr__(self, "field_path", path)
        object.__setattr__(self, "expected", redact_specification_value(path, self.expected))
        object.__setattr__(self, "actual", redact_specification_value(path, self.actual))

    @property
    def dotted_field_path(self) -> str:
        return ".".join(self.field_path)

    def sort_key(self) -> tuple[int, str, str, tuple[str, ...], str, str]:
        return (
            self.record_index if self.record_index is not None else -1,
            self.record_id or "",
            self.specification_id or "",
            self.field_path,
            self.error_code,
            self.message,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code,
            "severity": self.severity,
            "message": self.message,
            "record_id": self.record_id,
            "record_index": self.record_index,
            "specification_id": self.specification_id,
            "field_path": list(self.field_path),
            "expected": _safe_scalar(self.expected),
            "actual": _safe_scalar(self.actual),
        }


@dataclass(frozen=True, slots=True)
class SpecificationValidationReport:
    """Deterministic summary report for bulk specification validation."""

    records_processed: int
    valid_records: int
    invalid_records: int
    issues: tuple[SpecificationValidationIssue, ...] = ()

    def __post_init__(self) -> None:
        ordered = tuple(sorted(self.issues, key=lambda item: item.sort_key()))
        object.__setattr__(self, "issues", ordered)

    @property
    def is_valid(self) -> bool:
        return self.invalid_records == 0 and not any(i.severity == "error" for i in self.issues)

    def format_report(self) -> str:
        """Render a deterministic human-readable report matching Section 1.5 layout."""
        lines = [
            "SpecificationValidationReport",
            "",
            f"Records processed: {self.records_processed}",
            f"Valid records: {self.valid_records}",
            f"Invalid records: {self.invalid_records}",
        ]
        for issue in self.issues:
            header = issue.specification_id or issue.record_id or f"record[{issue.record_index}]"
            lines.append("")
            lines.append(header)
            lines.append(f"    {issue.error_code}")
            if issue.field_path:
                lines.append(f"    {issue.dotted_field_path}")
            if issue.expected is not None:
                lines.append(f"    Expected: {issue.expected}")
            if issue.actual is not None:
                lines.append(f"    Actual: {issue.actual}")
            if issue.expected is None and issue.actual is None and issue.message:
                lines.append(f"    {issue.message}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "records_processed": self.records_processed,
            "valid_records": self.valid_records,
            "invalid_records": self.invalid_records,
            "is_valid": self.is_valid,
            "issues": [issue.to_dict() for issue in self.issues],
        }


class BulkSpecificationError(SpecificationValidationError):
    """Raised when a bulk specification import/validation encounters one or more failures."""

    default_code: ClassVar[str] = "SPEC_VAL_BULK_FAILED"

    def __init__(
        self,
        message: str | None = None,
        *,
        report: SpecificationValidationReport,
        provider_id: Any = None,
        context: Mapping[str, object] | None = None,
    ) -> None:
        self.report: SpecificationValidationReport = report
        text = message or (
            f"Bulk specification validation failed "
            f"({report.invalid_records}/{report.records_processed} invalid)."
        )
        super().__init__(
            text,
            issues=report.issues,
            provider_id=provider_id,
            context=context,
        )


# ---------------------------------------------------------------------------
# Core exception translation with chaining (Section 1.6)
# ---------------------------------------------------------------------------


def translate_core_error(
    exc: BaseException,
    *,
    message: str | None = None,
    specification_id: Any = None,
    product_id: Any = None,
    instrument_id: Any = None,
    commodity_id: Any = None,
    field_path: str | Iterable[str] = (),
    provider_id: Any = None,
    version: Any = None,
    context: Mapping[str, object] | None = None,
) -> SpecificationError:
    """Wrap a Core Units, Calendar, or Conventions error in a SpecificationError preserving ``__cause__``."""
    if isinstance(exc, SpecificationError):
        return exc

    msg = message or str(exc)
    merged_ctx: dict[str, object] = dict(context or {})
    merged_ctx.setdefault("core_error_type", type(exc).__name__)
    if isinstance(exc, ConventionError) and exc.code:
        merged_ctx.setdefault("core_error_code", exc.code)

    target_cls: type[SpecificationError]
    if isinstance(exc, CommodityUnitError):
        name = type(exc).__name__
        if "Assay" in name:
            target_cls = MissingAssayError
        elif "FX" in name:
            target_cls = MissingFXConventionError
        elif "Basis" in name:
            target_cls = InvalidMeasurementBasisError
        else:
            target_cls = IncompatibleQuantityUnitError
    elif isinstance(exc, CommodityCalendarError):
        name = type(exc).__name__
        if "NotFound" in name or "UnknownCalendar" in name:
            target_cls = MissingCalendarReferenceError
        else:
            target_cls = InvalidDeliveryPeriodError
    elif isinstance(exc, ConventionError):
        name = type(exc).__name__
        if "NotFound" in name:
            target_cls = MissingConventionReferenceError
        elif "Version" in name:
            target_cls = IncompatibleDependencyVersionError
        else:
            target_cls = SpecificationDependencyError
    else:
        target_cls = SpecificationError

    return target_cls(
        msg,
        specification_id=specification_id,
        product_id=product_id,
        instrument_id=instrument_id,
        commodity_id=commodity_id,
        field_path=field_path,
        provider_id=provider_id,
        version=version,
        context=merged_ctx,
        cause=exc,
    )


# ---------------------------------------------------------------------------
# Introspection registries
# ---------------------------------------------------------------------------

ALL_SPECIFICATION_EXCEPTIONS: tuple[type[SpecificationError], ...] = (
    SpecificationError,
    SpecificationValidationError,
    InvalidSpecificationError,
    MissingSpecificationFieldError,
    InvalidSpecificationFieldError,
    IncompatibleSpecificationError,
    InvalidSpecificationReferenceError,
    IncompleteSpecificationError,
    SpecificationIdentifierError,
    InvalidIdentifierError,
    UnknownIdentifierError,
    AmbiguousIdentifierError,
    IdentifierCollisionError,
    InvalidNamespaceError,
    AliasConflictError,
    SpecificationClassificationError,
    UnknownCommodityError,
    UnsupportedCommodityError,
    UnsupportedInstrumentTypeError,
    InvalidClassificationError,
    IncompatibleClassificationError,
    QuotationSpecificationError,
    InvalidTickSizeError,
    InvalidTickTableError,
    InvalidTickGridError,
    OffTickPriceError,
    InvalidQuotationUnitError,
    InvalidQuotationBasisError,
    InvalidPriceScaleError,
    InvalidPriceBoundError,
    InvalidSpreadQuotationError,
    QuantitySpecificationError,
    InvalidLotSizeError,
    InvalidContractSizeError,
    InvalidContractMultiplierError,
    InvalidTradeSizeError,
    InvalidQuantityIncrementError,
    InvalidQuantityProfileError,
    InvalidQuantityToleranceError,
    QuantityOutsideToleranceError,
    IncompatibleQuantityUnitError,
    DeliverySpecificationError,
    UnknownDeliveryPointError,
    IneligibleDeliveryPointError,
    InvalidDeliveryMechanismError,
    InvalidDeliveryPeriodError,
    InvalidDeliveryProfileError,
    InvalidDeliverySubstitutionError,
    MissingDeliverySpecificationError,
    IncompatibleDeliverySpecificationError,
    QualitySpecificationError,
    UnknownGradeError,
    IneligibleGradeError,
    InvalidQualityAttributeError,
    InvalidQualityLimitError,
    InvalidMeasurementBasisError,
    MissingAssayError,
    InvalidGradeSubstitutionError,
    InvalidQualityAdjustmentError,
    IncompatibleGradeError,
    SettlementSpecificationError,
    InvalidSettlementMethodError,
    MissingSettlementReferenceError,
    InvalidSettlementCurrencyError,
    InvalidSettlementQuantityError,
    InvalidSettlementElectionError,
    IncompatibleSettlementMethodError,
    MissingSettlementSpecificationError,
    LifecycleSpecificationError,
    InvalidContractCycleError,
    InvalidContractTenorError,
    InvalidPromptSpecificationError,
    InvalidExpirySpecificationError,
    InvalidListingSpecificationError,
    InvalidNoticeSpecificationError,
    InvalidExerciseSpecificationError,
    InvalidLifecycleSequenceError,
    MissingLifecycleReferenceError,
    TradingSpecificationError,
    InvalidTradingVenueError,
    InvalidTradingSessionError,
    UnsupportedOrderTypeError,
    InvalidOrderQuantityError,
    InvalidTradingRestrictionError,
    InstrumentNotTradeableError,
    InvalidClearingSpecificationError,
    UnderlyingSpecificationError,
    MissingUnderlyingError,
    UnknownUnderlyingError,
    InvalidUnderlyingTypeError,
    IncompatibleUnderlyingError,
    InvalidUnderlyingSelectionError,
    CircularUnderlyingReferenceError,
    InvalidBasketSpecificationError,
    PricingSpecificationError,
    InvalidPricingMethodError,
    InvalidPricingFormulaError,
    InvalidPricingPeriodError,
    InvalidBenchmarkReferenceError,
    InvalidDifferentialSpecificationError,
    InvalidAveragingSpecificationError,
    InvalidPricingFallbackError,
    CurrencySpecificationError,
    InvalidCurrencyRoleError,
    IncompatibleCurrencyError,
    MissingCurrencySpecificationError,
    MissingFXConventionError,
    ContractualSpecificationError,
    InvalidContractualTermError,
    InvalidContractualOptionalityError,
    InvalidCapacitySpecificationError,
    InvalidStorageSpecificationError,
    InvalidSwingSpecificationError,
    IncompatibleContractualTermsError,
    RegulatorySpecificationError,
    InvalidRegulatoryReferenceError,
    InvalidJurisdictionError,
    InvalidEligibilitySpecificationError,
    SpecificationRegistryError,
    SpecificationNotFoundError,
    DuplicateSpecificationError,
    ProductNotFoundError,
    InstrumentNotFoundError,
    SpecificationRegistryFrozenError,
    SpecificationResolutionError,
    AmbiguousSpecificationError,
    ConflictingSpecificationError,
    MissingSpecificationContextError,
    SpecificationNotApplicableError,
    SpecificationFallbackError,
    CircularSpecificationReferenceError,
    SpecificationCompositionError,
    IncompatibleProfileError,
    MissingSpecificationComponentError,
    ConflictingSpecificationComponentError,
    InvalidCompositionError,
    SpecificationOverrideError,
    InvalidSpecificationOverrideError,
    ConflictingSpecificationOverrideError,
    ProtectedSpecificationFieldError,
    SpecificationOverrideNotPermittedError,
    SpecificationVersionError,
    InvalidSpecificationVersionError,
    SpecificationVersionNotFoundError,
    OverlappingSpecificationVersionError,
    HistoricalSpecificationUnavailableError,
    SpecificationSupersessionError,
    SpecificationSerialisationError,
    SpecificationDeserialisationError,
    UnsupportedSpecificationSchemaError,
    SpecificationMigrationError,
    InvalidSpecificationPayloadError,
    SpecificationProviderError,
    SpecificationProviderUnavailableError,
    SpecificationProviderNotFoundError,
    UnsupportedProviderCapabilityError,
    InvalidSpecificationProviderResponseError,
    SpecificationDependencyError,
    MissingCalendarReferenceError,
    MissingConventionReferenceError,
    MissingUnitReferenceError,
    MissingBenchmarkReferenceError,
    IncompatibleDependencyVersionError,
    BulkSpecificationError,
)

ALL_SPECIFICATION_WARNINGS: tuple[type[SpecificationWarning], ...] = (
    SpecificationWarning,
    DeprecatedSpecificationWarning,
    SyntheticSpecificationWarning,
    UnverifiedSpecificationWarning,
    SpecificationFallbackWarning,
    SpecificationOverrideWarning,
    SpecificationVersionWarning,
    SpecificationPrecisionWarning,
    SpecificationCompatibilityWarning,
    IncompleteSpecificationWarning,
    IdentifierDeprecationWarning,
    ProviderFallbackWarning,
    SpecificationMigrationWarning,
)
