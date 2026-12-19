from datetime import date

import pytest

from commodex.instruments.base.base import BaseInstrument
from commodex.instruments.base.context import InstrumentValidationContext
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.lifecycle.state.types import InstrumentState
from commodex.instruments.base.terms import (
    CurrencyTerms, LifecycleTerms, OptionalityTerms, PricingTerms, QuantityTerms, SettlementTerms,
)
from commodex.instruments.base.types import (
    InstrumentExposure, InstrumentLeg, InstrumentNotional, InstrumentObligation, InstrumentTerms,
    ObservationRequirement, UnderlyingReference,
)
from commodex.instruments.base.validation import (
    ValidationLevel, validate_complete, validate_exposure, validate_instrument, validate_legs,
    validate_notional, validate_terms,
)


def instrument(*, family="spot", refs=(), version="1", **terms):
    return BaseInstrument(
        instrument_id="I", instrument_type=family, version="1",
        specification_reference={"specification_id": "S", "version": version},
        terms=InstrumentTerms(**terms), underlying_references=refs,
    )


def errors(report):
    return {issue.code for issue in report.errors}


def test_reports_and_exceptions():
    assert "MISSING_INSTRUMENT_ID" in errors(validate_instrument({}))
    with pytest.raises(ValueError, match="MISSING_INSTRUMENT_ID"):
        validate_instrument({}, raise_on_error=True)
    data = instrument().to_dict(include_fingerprint=False)
    assert validate_instrument(data).is_valid
    data["terms"]["quantity_definition"] = {"quantity": "-1", "unit": "bbl"}
    assert not validate_instrument(data).is_valid
    data["terms"]["quantity_definition"] = ["bad"]
    assert not validate_instrument(data).is_valid


def test_versions_and_complete():
    item = instrument()
    draft = validate_instrument(item)
    assert draft.is_valid and draft.unresolved_dependencies[0].target_id == "S"
    assert "MISSING_REQUIRED_DEPENDENCY" in errors(validate_complete(item))
    providers = {"specification": {"S": {"version": "2"}}}
    assert "INCOMPATIBLE_DEPENDENCY" in errors(validate_complete(item, providers=providers))
    assert validate_complete(instrument(version=None), providers=providers).is_valid
    with pytest.raises(ValueError, match="MISSING_REQUIRED_DEPENDENCY"):
        validate_complete(item, raise_on_error=True)


@pytest.mark.parametrize("value, valid", [(None, False), ({"value": None}, False), (0, True)])
def test_observation(value, valid):
    item = instrument(observation_requirements=(
        ObservationRequirement(observation_id="OBS", observation_type="terminal_price", reference_id="PRICE"),
    ))
    providers = {"specification": {"S": {"version": "1"}}, "observation": {"PRICE": value}}
    result = validate_complete(item, providers=providers)
    assert result.is_valid == valid, result.issues
    assert [dep.target_id for dep in result.unresolved_dependencies] == ([] if valid else ["PRICE"])


def test_dimensions_and_negative_price():
    q = QuantityTerms(quantity=2, unit="bbl")
    price = PricingTerms(currency="USD", quotation_unit="USD/bbl", fixed_price=-5)
    assert validate_instrument(instrument(quantity=q, pricing=price)).is_valid
    assert "INCOMPATIBLE_QUOTATION" in errors(validate_instrument(
        instrument(quantity=QuantityTerms(quantity=3, unit="tonne"), pricing=price)))
    assert not validate_instrument(instrument(pricing=PricingTerms(quotation_unit="bad_unit_XYZ"))).is_valid
    bad = QuantityTerms(quantity=2, unit="bbl", parameters={"multiplier_unit": "kg"})
    assert not validate_instrument(instrument(quantity=bad)).is_valid
    assert not validate_terms(InstrumentTerms(parameters={"minimum_quantity": 20, "maximum_quantity": 5})).is_valid


def test_economic_checks():
    assert not validate_instrument(instrument(parameters={"settlement_outcomes": ["impossible"]})).is_valid
    physical = InstrumentObligation(obligation_id="D", obligation_type="physical")
    assert "MISSING_DELIVERY_TERMS" in errors(validate_instrument(instrument(obligations=(physical,))))
    assert "MISSING_UNDERLYING" in errors(validate_instrument(instrument(family="option")))
    assert "INVALID_EXERCISE_STYLE" in errors(validate_instrument(
        instrument(optionality=OptionalityTerms(exercise_style="impossible"))))
    assert "CIRCULAR_UNDERLYING" in errors(validate_instrument(
        instrument(refs=(UnderlyingReference(reference_id="I", instrument_id="I"),))))


def test_fx():
    price = PricingTerms(currency="EUR")
    cash = SettlementTerms(settlement_method="cash", settlement_currency="USD")
    assert "MISSING_FX_RULE" in errors(validate_instrument(instrument(pricing=price, settlement=cash)))
    fx = CurrencyTerms(quotation_currency="EUR", settlement_currency="USD", fx_reference_id="EURUSD")
    report = validate_instrument(instrument(pricing=price, settlement=cash, currency_terms=fx))
    assert report.is_valid, report.issues
    assert "EURUSD" in {dep.target_id for dep in report.unresolved_dependencies}


def test_legs_and_exposure():
    pair = (InstrumentLeg(leg_id="A", direction="long"), InstrumentLeg(leg_id="A", direction="short"))
    assert "LEGS_DUPLICATE_ID" in errors(validate_legs(pair))
    exposure = InstrumentExposure(underlying_reference=UnderlyingReference(reference_id="oil"),
                                  quantity_amount=1, unit="bbl")
    assert validate_exposure(exposure, expected_unit="gallon").is_valid
    assert not validate_exposure(exposure, expected_unit="tonne").is_valid


def test_temporal_and_context():
    item = instrument(effective_date=date(2027, 3, 1), lifecycle=LifecycleTerms(expiry_date=date(2027, 1, 1)))
    assert validate_instrument(item, level="structural").is_valid
    assert "INVALID_EXPIRY" in errors(validate_instrument(item, level="temporal"))
    assert "INVALID_EXPIRY" in errors(validate_instrument(item, level="lifecycle"))
    context = InstrumentValidationContext(require_quantity_definition=True, specification_version="2")
    report = validate_instrument(instrument(), context=context)
    assert report.validation_level == ValidationLevel.COMPLETE
    assert {"REQUIRED_BY_CONTEXT", "SPECIFICATION_VERSION"} <= errors(report)


def test_state_and_structural_sections():
    report = validate_instrument(instrument(), state=InstrumentState(instrument_id="OTHER"))
    assert "LIFECYCLE_ID" in errors(report)
    assert "INVALID_TERM_TYPE" in errors(validate_instrument(instrument(pricing="invalid")))
    assert not validate_notional(InstrumentNotional(currency="USD", amount=None)).is_valid
    assert validate_notional(InstrumentNotional(currency="USD", amount=5)).is_valid


def test_nested_references_and_version_evidence():
    item = instrument(
        pricing=PricingTerms(benchmark_reference=BenchmarkReference(benchmark_id="B")),
        legs=(InstrumentLeg(leg_id="A", underlying_reference=UnderlyingReference(
            reference_id="REF", instrument_id="OTHER")),),
    )
    result = validate_complete(item, providers={"specification": {"S": {}}})
    assert "INCOMPATIBLE_DEPENDENCY" in errors(result)
    assert {"B", "OTHER"} <= {d.target_id for d in result.unresolved_dependencies}


@pytest.mark.parametrize("level", list(ValidationLevel))
def test_each_level_on_minimal_definition(level):
    report = validate_instrument(instrument(), level=level, providers={"specification": {"S": {"version": "1"}}})
    assert report.is_valid, report.issues
    assert report.validation_level is level
