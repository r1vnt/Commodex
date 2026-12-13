"""Unit tests for commodex.core.conventions.exceptions."""

from __future__ import annotations

from datetime import date
import pickle
import warnings

import pytest

from commodex.core.calendar.exceptions import UnknownCalendarError
from commodex.core.conventions.adapters.base import (
    AdapterError,
    ConventionNotFoundError as AdapterConventionNotFoundError,
)
from commodex.core.conventions.enums import ConventionFamily
from commodex.core.conventions.exceptions import (
    ALL_CONVENTION_EXCEPTIONS,
    ALL_CONVENTION_WARNINGS,
    AmbiguousConventionError,
    BatchConventionError,
    BatchErrorCollector,
    CircularConventionReferenceError,
    CommodexError,
    ConflictingConventionError,
    ConflictingOverrideError,
    ConventionAliasError,
    ConventionAlreadyRegisteredError,
    ConventionCalculationError,
    ConventionDependencyError,
    ConventionDeserialisationError,
    ConventionError,
    ConventionFallbackError,
    ConventionFallbackWarning,
    ConventionFamilyNotFoundError,
    ConventionMigrationError,
    ConventionNotApplicableError,
    ConventionNotFoundError,
    ConventionOverrideError,
    ConventionOverrideWarning,
    ConventionPrecisionWarning,
    ConventionProviderError,
    ConventionProviderNotFoundError,
    ConventionProviderUnavailableError,
    ConventionRegistryError,
    ConventionRegistryFrozenError,
    ConventionResolutionError,
    ConventionSerialisationError,
    ConventionSupersessionError,
    ConventionValidationError,
    ConventionVersionError,
    ConventionVersionNotFoundError,
    ConventionVersionWarning,
    ConventionWarning,
    DeprecatedConventionWarning,
    DuplicateConventionError,
    HistoricalConventionUnavailableError,
    IncompatibleConventionError,
    IncompatibleConventionVersionError,
    InvalidAccrualPeriodError,
    InvalidConventionContextError,
    InvalidConventionError,
    InvalidConventionParameterError,
    InvalidConventionPayloadError,
    InvalidConventionReferenceError,
    InvalidConventionVersionError,
    InvalidDayCountError,
    InvalidOverrideError,
    InvalidPricingReferenceError,
    InvalidProviderResponseError,
    InvalidSettlementError,
    MissingConventionContextError,
    MissingConventionParameterError,
    MissingSettlementInputError,
    OverlappingEffectivePeriodError,
    OverrideNotPermittedError,
    OverrideTargetNotFoundError,
    ProtectedConventionFieldError,
    REDACTED_VALUE,
    SyntheticConventionWarning,
    UnsupportedConventionTypeError,
    UnsupportedSchemaVersionError,
    UnverifiedConventionWarning,
    emit_convention_warning,
    sanitize_context,
    wrap_dependency_error,
)
from commodex.core.conventions.overrides import OverrideError, OverridePolicyViolationError
from commodex.core.conventions.resolution import AmbiguousResolutionError, ResolutionError
from commodex.core.conventions.serialisation import SchemaVersionError, SerialisationError
from commodex.core.conventions.validation import (
    ConventionValidationError as ValidationModuleError,
)
from commodex.core.units.exceptions import AmbiguousUnitError


def test_exception_hierarchy_codes_and_module_integration() -> None:
    # Every exception inherits from ConventionError -> CommodexError and has a unique default code
    seen_codes: set[str] = set()
    for exc_cls in ALL_CONVENTION_EXCEPTIONS:
        assert issubclass(exc_cls, ConventionError)
        assert issubclass(exc_cls, CommodexError)
        assert exc_cls.default_code.startswith("CONV_")
        assert exc_cls.default_code not in seen_codes, f"Duplicate code {exc_cls.default_code}"
        seen_codes.add(exc_cls.default_code)

    # Branch hierarchy checks (Section 5.1)
    assert issubclass(InvalidConventionError, ConventionValidationError)
    assert issubclass(InvalidConventionParameterError, ConventionValidationError)
    assert issubclass(MissingConventionParameterError, ConventionValidationError)
    assert issubclass(InvalidConventionContextError, ConventionValidationError)
    assert issubclass(IncompatibleConventionError, ConventionValidationError)
    assert issubclass(InvalidConventionReferenceError, ConventionValidationError)

    assert issubclass(ConventionNotFoundError, ConventionRegistryError)
    assert issubclass(ConventionAlreadyRegisteredError, DuplicateConventionError)
    assert issubclass(DuplicateConventionError, ConventionRegistryError)
    assert issubclass(ConventionFamilyNotFoundError, ConventionRegistryError)
    assert issubclass(ConventionAliasError, ConventionRegistryError)
    assert issubclass(ConventionRegistryFrozenError, (ConventionRegistryError, RuntimeError))

    assert issubclass(AmbiguousConventionError, ConventionResolutionError)
    assert issubclass(ConflictingConventionError, ConventionResolutionError)
    assert issubclass(ConventionNotApplicableError, ConventionResolutionError)
    assert issubclass(MissingConventionContextError, ConventionResolutionError)
    assert issubclass(ConventionFallbackError, ConventionResolutionError)
    assert issubclass(CircularConventionReferenceError, ConventionResolutionError)

    assert issubclass(InvalidOverrideError, ConventionOverrideError)
    assert issubclass(ConflictingOverrideError, ConventionOverrideError)
    assert issubclass(ProtectedConventionFieldError, OverrideNotPermittedError)
    assert issubclass(OverrideNotPermittedError, ConventionOverrideError)
    assert issubclass(OverrideTargetNotFoundError, ConventionOverrideError)

    assert issubclass(InvalidConventionVersionError, ConventionVersionError)
    assert issubclass(ConventionVersionNotFoundError, ConventionVersionError)
    assert issubclass(IncompatibleConventionVersionError, ConventionVersionError)
    assert issubclass(OverlappingEffectivePeriodError, ConventionVersionError)
    assert issubclass(HistoricalConventionUnavailableError, ConventionVersionError)
    assert issubclass(ConventionSupersessionError, ConventionVersionError)

    assert issubclass(ConventionDeserialisationError, ConventionSerialisationError)
    assert issubclass(UnsupportedConventionTypeError, ConventionSerialisationError)
    assert issubclass(UnsupportedSchemaVersionError, ConventionSerialisationError)
    assert issubclass(ConventionMigrationError, ConventionSerialisationError)
    assert issubclass(InvalidConventionPayloadError, ConventionSerialisationError)

    assert issubclass(ConventionProviderUnavailableError, (ConventionProviderError, RuntimeError))
    assert issubclass(ConventionProviderNotFoundError, ConventionProviderError)
    assert issubclass(InvalidProviderResponseError, ConventionProviderError)

    assert issubclass(InvalidAccrualPeriodError, ConventionCalculationError)
    assert issubclass(InvalidDayCountError, ConventionCalculationError)
    assert issubclass(InvalidSettlementError, ConventionCalculationError)
    assert issubclass(MissingSettlementInputError, ConventionCalculationError)
    assert issubclass(InvalidPricingReferenceError, ConventionCalculationError)
    assert issubclass(ConventionDependencyError, ConventionCalculationError)

    # Integration with sibling convention modules
    assert ValidationModuleError is ConventionValidationError
    assert issubclass(ResolutionError, ConventionResolutionError)
    assert issubclass(AmbiguousResolutionError, AmbiguousConventionError)
    assert issubclass(OverrideError, ConventionOverrideError)
    assert issubclass(OverridePolicyViolationError, OverrideNotPermittedError)
    assert issubclass(SerialisationError, ConventionSerialisationError)
    assert issubclass(SchemaVersionError, UnsupportedSchemaVersionError)
    assert issubclass(AdapterError, ConventionProviderError)
    assert issubclass(AdapterConventionNotFoundError, (ConventionNotFoundError, KeyError))


def test_structured_formatting_versions_redaction_and_pickle() -> None:
    err = AmbiguousConventionError(
        "Both conventions match the requested context\nwith identical resolution precedence.",
        family=ConventionFamily.SETTLEMENT,
        context={
            "product": "NATURAL_GAS",
            "market": "CUSTOM.GAS",
            "effective_date": date(2027, 1, 1),
        },
        candidates=("CUSTOM.GAS.SETTLEMENT.V1", "CUSTOM.GAS.SETTLEMENT.V2"),
    )
    rendered = str(err)
    assert "AmbiguousConventionError [CONV_RES_002]" in rendered
    assert "Family: settlement" in rendered
    assert "Product: NATURAL_GAS" in rendered
    assert "Market: CUSTOM.GAS" in rendered
    assert "Effective date: 2027-01-01" in rendered
    assert "Conflicting candidates:" in rendered
    assert "    CUSTOM.GAS.SETTLEMENT.V1" in rendered
    assert "    CUSTOM.GAS.SETTLEMENT.V2" in rendered
    assert "Reason:" in rendered

    # Requested vs available versions & pickle round-trip
    ver_err = ConventionVersionNotFoundError(
        "Requested version is not registered",
        convention_id="CUSTOM.DAY_COUNT.ACT360",
        family="day_count",
        requested_version="3.0.0",
        available_versions=("1.0.0", "2.0.0"),
    )
    assert ver_err.requested_version == "3.0.0"
    assert ver_err.available_versions == ("1.0.0", "2.0.0")
    assert "Requested version: 3.0.0" in str(ver_err)
    assert "Available versions: 1.0.0, 2.0.0" in str(ver_err)

    restored = pickle.loads(pickle.dumps(ver_err))
    assert type(restored) is ConventionVersionNotFoundError
    assert restored.to_dict() == ver_err.to_dict()

    # Credential & confidential data redaction
    secret_ctx = sanitize_context(
        {
            "provider": "vendor_feed",
            "api_key": "sk-live-99999",
            "authorization": "Bearer supersecretjwt",
            "confidential_terms": "private bilateral margin",
            "nested": {"password": "hunter2", "endpoint": "https://user:pass123@api.example.com/v1"},
        }
    )
    assert secret_ctx["api_key"] == REDACTED_VALUE
    assert secret_ctx["authorization"] == REDACTED_VALUE
    assert secret_ctx["confidential_terms"] == REDACTED_VALUE
    assert secret_ctx["nested"]["password"] == REDACTED_VALUE
    assert "pass123" not in secret_ctx["nested"]["endpoint"]

    provider_err = ConventionProviderUnavailableError(
        "Failed calling https://svc:topsecret@provider.local with Bearer abcdef1234",
        context={"api_key": "k-secret", "retry_after_s": 10},
    )
    assert provider_err.recoverable is True
    assert InvalidProviderResponseError("Malformed payload").recoverable is False
    assert "topsecret" not in str(provider_err)
    assert "abcdef1234" not in str(provider_err)
    assert "k-secret" not in str(provider_err)
    assert "topsecret" not in provider_err.to_dict()["message"]


def test_dependency_wrapping_batch_collector_and_warnings() -> None:
    # Calendar & Units exception interoperability with preserved chaining
    cal_exc = UnknownCalendarError(
        "Calendar ICE_ENERGY not found",
        calendar_id="ICE_ENERGY",
        requested_date=date(2027, 1, 15),
        version="2027.1",
    )
    wrapped_cal = wrap_dependency_error(cal_exc, convention_id="CUSTOM.GAS.FLOW", family="day_count")
    assert isinstance(wrapped_cal, ConventionDependencyError)
    assert wrapped_cal.__cause__ is cal_exc
    assert wrapped_cal.underlying_exception is cal_exc
    assert wrapped_cal.context["dependency_domain"] == "calendar"
    assert wrapped_cal.context["calendar_id"] == "ICE_ENERGY"
    assert wrapped_cal.context["calendar_version"] == "2027.1"

    unit_exc = AmbiguousUnitError("Unit 'ton' requires metric/short/long qualification")
    wrapped_unit = wrap_dependency_error(unit_exc, convention_id="CUSTOM.METALS.QTY", family="quantity")
    assert isinstance(wrapped_unit, ConventionDependencyError)
    assert wrapped_unit.__cause__ is unit_exc
    assert wrapped_unit.context["dependency_domain"] == "units"
    assert wrapped_unit.context["dependency_error_type"] == "AmbiguousUnitError"

    # Batch error reporting
    collector = BatchErrorCollector(operation="bulk_validate", family="settlement")
    collector.record(0, InvalidConventionParameterError("Negative tolerance", field="tolerance"), item_id="CONV.A")
    collector.record(2, cal_exc, item_id="CONV.C")
    assert collector.has_errors is True
    report = collector.to_dict()
    assert report["failed_count"] == 2
    assert report["items"][0]["item_id"] == "CONV.A"
    assert report["items"][1]["error"]["code"] == "CONV_CLC_007"

    with pytest.raises(BatchConventionError) as exc_info:
        collector.raise_if_errors(total_items=3)
    batch_err = exc_info.value
    assert batch_err.failed_count == 2
    assert batch_err.total_items == 3
    assert batch_err.recoverable is False
    assert len(batch_err.to_dict()["items"]) == 2

    # Warning hierarchy & individual filtering (Section 5.3)
    for warn_cls in ALL_CONVENTION_WARNINGS:
        assert issubclass(warn_cls, ConventionWarning)
        assert issubclass(warn_cls, UserWarning)
    assert set(ALL_CONVENTION_WARNINGS) == {
        ConventionWarning,
        DeprecatedConventionWarning,
        ConventionFallbackWarning,
        UnverifiedConventionWarning,
        SyntheticConventionWarning,
        ConventionOverrideWarning,
        ConventionVersionWarning,
        ConventionPrecisionWarning,
    }

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        warnings.filterwarnings("ignore", category=DeprecatedConventionWarning)
        emit_convention_warning(
            "Convention deprecated",
            category=DeprecatedConventionWarning,
            convention_id="OLD.CONV",
        )
        emit_convention_warning(
            "Using fallback benchmark",
            category=ConventionFallbackWarning,
            convention_id="NEW.CONV",
            code="CONV_WARN_002",
        )
    assert len(caught) == 1
    assert caught[0].category is ConventionFallbackWarning
    assert "[CONV_WARN_002]" in str(caught[0].message)
    assert "(NEW.CONV)" in str(caught[0].message)
