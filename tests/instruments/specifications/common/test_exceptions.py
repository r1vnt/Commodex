"""Unit tests for commodex.instruments.specifications.exceptions (Section 8.1)."""

from __future__ import annotations

from decimal import Decimal
import warnings

import pytest

from commodex.core.calendar.exceptions import InvalidCalendarError, UnknownCalendarError
from commodex.core.conventions.exceptions import (
    CommodexError,
    ConventionNotFoundError,
    ConventionVersionError,
)
from commodex.core.units.exceptions import (
    CommodityUnitError,
    IncompatibleAnalyticalBasisError,
    MissingAssayError as CoreMissingAssayError,
    MissingFXRateError,
)
from commodex.instruments.specifications.exceptions import (
    ALL_SPECIFICATION_EXCEPTIONS,
    ALL_SPECIFICATION_WARNINGS,
    AmbiguousIdentifierError,
    BulkSpecificationError,
    ConflictingSpecificationError,
    ContractualSpecificationError,
    CurrencySpecificationError,
    DeliverySpecificationError,
    DeprecatedSpecificationWarning,
    ERROR_CODE_PREFIXES,
    IdentifierCollisionError,
    IdentifierDeprecationWarning,
    IncompatibleDependencyVersionError,
    IncompatibleQuantityUnitError,
    IncompleteSpecificationWarning,
    InvalidDeliveryPeriodError,
    InvalidLotSizeError,
    InvalidMeasurementBasisError,
    InvalidTickSizeError,
    LifecycleSpecificationError,
    MissingAssayError,
    MissingCalendarReferenceError,
    MissingConventionReferenceError,
    MissingFXConventionError,
    OffTickPriceError,
    PricingSpecificationError,
    ProviderFallbackWarning,
    QualitySpecificationError,
    QuantitySpecificationError,
    QuotationSpecificationError,
    REDACTED_VALUE,
    RegulatorySpecificationError,
    SettlementSpecificationError,
    SpecificationClassificationError,
    SpecificationCompatibilityWarning,
    SpecificationCompositionError,
    SpecificationDependencyError,
    SpecificationError,
    SpecificationFallbackWarning,
    SpecificationIdentifierError,
    SpecificationMigrationWarning,
    SpecificationNotFoundError,
    SpecificationOverrideError,
    SpecificationOverrideWarning,
    SpecificationPrecisionWarning,
    SpecificationProviderError,
    SpecificationProviderUnavailableError,
    SpecificationRegistryError,
    SpecificationResolutionError,
    SpecificationSerialisationError,
    SpecificationValidationError,
    SpecificationValidationIssue,
    SpecificationValidationReport,
    SpecificationVersionError,
    SpecificationVersionWarning,
    SpecificationWarning,
    SyntheticSpecificationWarning,
    TradingSpecificationError,
    UnderlyingSpecificationError,
    UnverifiedSpecificationWarning,
    emit_specification_warning,
    redact_specification_value,
    translate_core_error,
)


def test_exception_inheritance_and_unique_codes() -> None:
    # 1. Every specification exception derives from SpecificationError -> CommodexError
    for exc_cls in ALL_SPECIFICATION_EXCEPTIONS:
        assert issubclass(exc_cls, SpecificationError)
        assert issubclass(exc_cls, CommodexError)
        assert exc_cls.default_code.startswith("SPEC_")

    # 2. All default codes across concrete classes are unique and use documented prefixes
    codes = [exc_cls.default_code for exc_cls in ALL_SPECIFICATION_EXCEPTIONS]
    assert len(codes) == len(set(codes)), "Duplicate default error codes detected"

    category_roots = {
        "validation": SpecificationValidationError,
        "identifiers": SpecificationIdentifierError,
        "classification": SpecificationClassificationError,
        "quotation": QuotationSpecificationError,
        "quantity": QuantitySpecificationError,
        "delivery": DeliverySpecificationError,
        "quality": QualitySpecificationError,
        "settlement": SettlementSpecificationError,
        "lifecycle": LifecycleSpecificationError,
        "trading": TradingSpecificationError,
        "underlying": UnderlyingSpecificationError,
        "pricing": PricingSpecificationError,
        "currency": CurrencySpecificationError,
        "contractual": ContractualSpecificationError,
        "regulatory": RegulatorySpecificationError,
        "registry": SpecificationRegistryError,
        "resolution": SpecificationResolutionError,
        "composition": SpecificationCompositionError,
        "overrides": SpecificationOverrideError,
        "versioning": SpecificationVersionError,
        "serialisation": SpecificationSerialisationError,
        "providers": SpecificationProviderError,
        "dependencies": SpecificationDependencyError,
    }
    for key, cls in category_roots.items():
        assert cls.default_code.startswith(ERROR_CODE_PREFIXES[key])

    # Specific documented subclasses & codes
    assert issubclass(InvalidTickSizeError, QuotationSpecificationError)
    assert InvalidTickSizeError.default_code == "SPEC_QUOTE_INVALID_TICK"
    assert OffTickPriceError.default_code == "SPEC_QUOTE_OFF_GRID"
    assert issubclass(AmbiguousIdentifierError, (SpecificationIdentifierError, LookupError))
    assert issubclass(IdentifierCollisionError, (SpecificationIdentifierError, ValueError))
    assert issubclass(SpecificationNotFoundError, (SpecificationRegistryError, LookupError))


def test_structured_metadata_nested_field_paths_and_empty_metadata() -> None:
    # 3, 4, 5. Custom message, structured metadata, nested field paths
    err = InvalidTickSizeError(
        "Tick size must be strictly positive",
        specification_id="EXAMPLE.OIL.FUTURE",
        product_id="OIL_FUT",
        instrument_id="OIL_FUT_202706",
        commodity_id="CRUDE_OIL",
        field_path=("quotation", "tick_table", "bands", "0", "tick_size"),
        expected="positive decimal",
        actual=Decimal("-0.01"),
        provider_id="vendor_feed",
        version="2.1.0",
        context={"venue": "SYNTH_EX", "currency": "USD"},
    )
    assert str(err) == "Tick size must be strictly positive"
    assert err.code == "SPEC_QUOTE_INVALID_TICK"
    assert err.specification_id == "EXAMPLE.OIL.FUTURE"
    assert err.product_id == "OIL_FUT"
    assert err.instrument_id == "OIL_FUT_202706"
    assert err.commodity_id == "CRUDE_OIL"
    assert err.field_path == ("quotation", "tick_table", "bands", "0", "tick_size")
    assert err.dotted_field_path == "quotation.tick_table.bands.0.tick_size"
    assert err.expected == "positive decimal"
    assert err.actual == Decimal("-0.01")
    assert err.provider_id == "vendor_feed"
    assert err.version == "2.1.0"
    assert err.retryable is False
    payload = err.to_dict()
    assert payload["code"] == "SPEC_QUOTE_INVALID_TICK"
    assert payload["field_path"] == ["quotation", "tick_table", "bands", "0", "tick_size"]
    assert payload["actual"] == "-0.01"

    # Dotted string path normalisation & empty metadata handling
    empty = SpecificationError("Minimal error", field_path="delivery.location_id")
    assert empty.field_path == ("delivery", "location_id")
    assert empty.specification_id is None
    assert empty.product_id is None
    assert empty.context == {}
    assert empty.retryable is False

    bare = SpecificationError("Bare error")
    assert bare.field_path == ()
    assert bare.dotted_field_path == ""
    assert bare.to_dict()["context"] == {}


def test_sensitive_metadata_redaction_and_retryability() -> None:
    # 10. Sensitive credentials / confidential metadata redacted
    err = SpecificationProviderUnavailableError(
        "Upstream vendor timed out",
        provider_id="proprietary_vendor",
        field_path=("provider", "api_key"),
        actual="sk-live-secret-9999",
        context={
            "endpoint": "https://internal.local/specs",
            "api_key": "sk-live-secret-9999",
            "authorization": "Bearer eyJhbGciOi...",
            "nda_counterparty": "Secret Desk",
        },
    )
    # 11. Provider availability failure is retryable; invalid definition is not
    assert err.retryable is True
    assert err.actual == REDACTED_VALUE
    assert err.context["api_key"] == REDACTED_VALUE
    assert err.context["authorization"] == REDACTED_VALUE
    assert err.context["nda_counterparty"] == REDACTED_VALUE
    assert err.context["endpoint"] == "https://internal.local/specs"
    assert redact_specification_value(("auth", "password"), "hunter2") == REDACTED_VALUE
    assert redact_specification_value(("quotation", "currency"), "USD") == "USD"

    assert InvalidLotSizeError("Lot size cannot be zero").retryable is False


def test_warning_hierarchy_and_individual_filtering() -> None:
    # 7. Individual warning categories are filterable via standard warnings module
    assert len(ALL_SPECIFICATION_WARNINGS) == 13
    for warn_cls in ALL_SPECIFICATION_WARNINGS:
        assert issubclass(warn_cls, SpecificationWarning)
        assert issubclass(warn_cls, UserWarning)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("ignore", SpecificationWarning)
        warnings.simplefilter("always", SyntheticSpecificationWarning)
        emit_specification_warning("Deprecated alias used", DeprecatedSpecificationWarning)
        emit_specification_warning("Synthetic example spec", SyntheticSpecificationWarning)
        emit_specification_warning("Fallback provider used", ProviderFallbackWarning)
        emit_specification_warning("Schema migrated", SpecificationMigrationWarning)

    assert len(caught) == 1
    assert caught[0].category is SyntheticSpecificationWarning
    assert "Synthetic example spec" in str(caught[0].message)

    # Reject non-SpecificationWarning category
    with pytest.raises(TypeError):
        emit_specification_warning("bad", RuntimeWarning)  # type: ignore[arg-type]


def test_batch_validation_report_and_bulk_specification_error() -> None:
    # 8. Batch failure reporting preserves all issues in deterministic order
    issue_c = SpecificationValidationIssue(
        error_code="SPEC_QUAL_INCOMPATIBLE_GRADE",
        message="Grade incompatible with commodity",
        record_id="EXAMPLE.COPPER.FUTURE",
        record_index=2,
        specification_id="EXAMPLE.COPPER.FUTURE",
        field_path=("delivery", "eligible_grade_ids"),
    )
    issue_a = SpecificationValidationIssue(
        error_code="SPEC_QUOTE_INVALID_TICK",
        message="Tick size must be positive",
        record_id="EXAMPLE.OIL.FUTURE",
        record_index=0,
        specification_id="EXAMPLE.OIL.FUTURE",
        field_path="quotation.tick_size",
        expected="positive decimal",
        actual=Decimal("-0.01"),
    )
    issue_b = SpecificationValidationIssue(
        error_code="SPEC_DEP_MISSING_CALENDAR",
        message="Delivery calendar not registered",
        record_id="EXAMPLE.POWER.FUTURE",
        record_index=1,
        specification_id="EXAMPLE.POWER.FUTURE",
        field_path=("lifecycle", "delivery_calendar_id"),
    )
    # Supply unsorted; report must order deterministically
    report = SpecificationValidationReport(
        records_processed=150,
        valid_records=147,
        invalid_records=3,
        issues=(issue_c, issue_a, issue_b),
    )
    assert report.is_valid is False
    assert [i.specification_id for i in report.issues] == [
        "EXAMPLE.OIL.FUTURE",
        "EXAMPLE.POWER.FUTURE",
        "EXAMPLE.COPPER.FUTURE",
    ]
    rendered = report.format_report()
    assert "SpecificationValidationReport" in rendered
    assert "Records processed: 150" in rendered
    assert "Valid records: 147" in rendered
    assert "Invalid records: 3" in rendered
    assert "SPEC_QUOTE_INVALID_TICK" in rendered
    assert "quotation.tick_size" in rendered
    assert "Expected: positive decimal" in rendered
    assert "Actual: -0.01" in rendered
    assert "SPEC_DEP_MISSING_CALENDAR" in rendered
    assert "SPEC_QUAL_INCOMPATIBLE_GRADE" in rendered

    bulk_err = BulkSpecificationError(report=report, provider_id="bulk_json")
    assert isinstance(bulk_err, SpecificationValidationError)
    assert len(bulk_err.issues) == 3
    assert bulk_err.report is report


def test_exception_chaining_and_core_error_translation() -> None:
    # 6 & 12. Exception chaining & Core Units / Calendar / Conventions translation
    unit_exc = CommodityUnitError("Cannot convert bbl to tonne without density")
    translated_unit = translate_core_error(
        unit_exc,
        specification_id="OIL.SPEC",
        field_path=("quantity", "unit"),
    )
    assert isinstance(translated_unit, IncompatibleQuantityUnitError)
    assert translated_unit.__cause__ is unit_exc
    assert translated_unit.specification_id == "OIL.SPEC"
    assert translated_unit.field_path == ("quantity", "unit")

    assay_exc = CoreMissingAssayError("API gravity required")
    assert isinstance(translate_core_error(assay_exc), MissingAssayError)

    fx_exc = MissingFXRateError("EUR/USD fixing missing")
    assert isinstance(translate_core_error(fx_exc), MissingFXConventionError)

    basis_exc = IncompatibleAnalyticalBasisError("LHV vs HHV conflict")
    assert isinstance(translate_core_error(basis_exc), InvalidMeasurementBasisError)

    cal_missing = UnknownCalendarError("Unknown calendar POWER_DE")
    translated_cal = translate_core_error(cal_missing, specification_id="PWR.1")
    assert isinstance(translated_cal, MissingCalendarReferenceError)
    assert translated_cal.__cause__ is cal_missing

    cal_invalid = InvalidCalendarError("Invalid delivery date range")
    assert isinstance(translate_core_error(cal_invalid), InvalidDeliveryPeriodError)

    conv_missing = ConventionNotFoundError("Settlement convention missing")
    assert isinstance(translate_core_error(conv_missing), MissingConventionReferenceError)

    conv_ver = ConventionVersionError("Convention version incompatible")
    assert isinstance(translate_core_error(conv_ver), IncompatibleDependencyVersionError)

    # Explicit raise ... from preserves __cause__
    with pytest.raises(IncompatibleQuantityUnitError) as exc_info:
        try:
            raise unit_exc
        except CommodityUnitError as raw:
            raise IncompatibleQuantityUnitError(
                "Instrument quantity unit is incompatible with its quotation basis.",
                specification_id="OIL.SPEC",
                field_path=("quantity", "unit"),
            ) from raw
    assert exc_info.value.__cause__ is unit_exc
