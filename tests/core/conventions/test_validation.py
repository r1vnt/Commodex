from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions import (
    ConventionContext,
    ConventionMetadata,
    ConventionOverride,
    ConventionRegistry,
    ConventionSource,
    ConventionSpec,
    ConventionValidationError,
    ConventionValidator,
    EffectivePeriod,
    validate_convention,
)


SPEC = ConventionSpec("desk:custom", "pricing", "1")


@pytest.mark.parametrize(("parameters", "category"), [
    ({"denominator": True}, "structural"),
    ({"duration_days": "five"}, "structural"),
    ({"benchmark_id": " "}, "structural"),
    ({"denominator": 0}, "mathematical"),
    ({"denominator": Decimal("-1")}, "mathematical"),
    ({"duration": timedelta(microseconds=-1)}, "mathematical"),
    ({"unit": "nonexistent_desk_unit"}, "referential"),
    ({"price_unit": "USD/kg", "settlement_quantity_unit": "m3"}, "dimensional"),
    ({"price_unit": "kg", "quantity_unit": "kg"}, "dimensional"),
    ({"settlement_type": "cash", "delivery_type": "physical"}, "contractual"),
    ({"settlement_type": "physical", "requires_delivery": False}, "contractual"),
])
def test_invalid_parameters(parameters, category):
    with pytest.raises(ConventionValidationError) as error:
        validate_convention(replace(SPEC, parameters=parameters))
    assert error.value.category == category


def test_valid_custom_price_needs_no_market_attestation():
    spec = replace(SPEC, parameters={"price_unit": "USD/kg", "quantity_unit": "tonne"})
    assert validate_convention(spec) is None
    assert spec.metadata.sources == ()
    source = ConventionSource("claimed exchange")
    with pytest.raises(ConventionValidationError, match="mathematical"):
        validate_convention(replace(
            spec, parameters={"denominator": 0}, metadata=ConventionMetadata(sources=(source,))
        ))


def test_reference_and_required_field_checks():
    validator = ConventionValidator(
        calendar_ids={"GB"}, benchmark_ids={"TEST"}, required_parameters={"calendar_id"}
    )
    registry = ConventionRegistry()
    with pytest.raises(ConventionValidationError, match="Missing parameter"):
        registry.register(SPEC, validator=validator)
    for calendar, benchmark in [("GB", "UNKNOWN"), ("UNKNOWN", "TEST")]:
        spec = replace(SPEC, parameters={"calendar_id": calendar, "benchmark_id": benchmark})
        with pytest.raises(ConventionValidationError, match="referential"):
            registry.register(spec, validator=validator)
    assert not registry.contains(SPEC.reference)
    valid = replace(SPEC, parameters={"calendar_id": "GB", "benchmark_id": "TEST"})
    registry.register(valid, validator=validator)
    with pytest.raises(ConventionValidationError, match="referential"):
        validator.validate(valid, context=ConventionContext(calendar_id="UNKNOWN"))


def test_context_and_override_validation():
    spec = replace(SPEC, parameters={"instrument_types": ["swap"], "denominator": 360})
    registry = ConventionRegistry()
    registry.register(spec)
    with pytest.raises(ValueError, match="contextual"):
        registry.resolve(spec.convention_id, ConventionContext(instrument_type="future"))
    context = ConventionContext(instrument_type="swap")
    override = ConventionOverride(spec.reference, {"denominator": 0}, "invalid change")
    with pytest.raises(ConventionValidationError, match="mathematical"):
        registry.resolve(spec.reference, context, override=override)
    assert registry.resolve(spec.reference, context).spec is spec


def test_catalogue_temporal_and_conflict_checks():
    validator = ConventionValidator()
    boundary = date(2026, 1, 1)
    old = replace(SPEC, effective_period=EffectivePeriod(end=boundary))
    new = replace(SPEC, version="2", effective_period=EffectivePeriod(start=boundary))
    validator.validate_catalogue([old, new])
    with pytest.raises(ConventionValidationError, match="temporal"):
        validator.validate(old, context=ConventionContext(effective_date=boundary))
    with pytest.raises(ConventionValidationError, match="Overlapping"):
        validator.validate_catalogue([SPEC, new])
    params = {"selection_key": "gas", "precedence": 1}
    a = replace(SPEC, parameters=params)
    b = replace(a, convention_id="other")
    with pytest.raises(ConventionValidationError, match="conflict"):
        validator.validate_catalogue([a, b])
    validator.validate_catalogue([a, replace(b, parameters={**params, "precedence": 2})])
    validator.validate_catalogue([SPEC, b])


def test_provider_validation_is_independent_of_registration():
    class External:
        provider_id = "example"

        def list_conventions(self, *, family=None):
            return (SPEC,)

        def get_convention(self, convention_id, *, context=None):
            return SPEC

    provider = External()
    ConventionValidator().validate_provider(provider)
    with pytest.raises(ConventionValidationError, match="provider.*Missing parameter"):
        ConventionValidator(required_parameters={"price_unit"}).validate_provider(provider)
    with pytest.raises(ConventionValidationError, match="provider"):
        ConventionValidator().validate_provider(object())
