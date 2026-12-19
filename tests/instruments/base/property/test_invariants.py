"""Cross-module invariants on synthetic definitions and exact magnitudes."""
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from hypothesis import given, settings, strategies as st

from commodex.instruments.base import (
    BaseInstrument, FixedQuantity, InstrumentConstraint, InstrumentExposure,
    InstrumentTerms, UnderlyingReference, validate_complete, versioning,
)
from commodex.instruments.base.constraints import ConstraintEvaluationStatus, evaluate_constraint
from commodex.instruments.base.dependencies import resolve_dependencies
from commodex.instruments.base.direction import ALL_DIRECTION_ENUMS, reverse_direction, to_signed_quantity
from commodex.instruments.base.exposure import aggregate_compatible_exposures
from commodex.instruments.base.fingerprinting import fingerprint_dependencies
from commodex.instruments.base.notional import calculate_gross_notional, calculate_notional
from commodex.instruments.base.quantity import convert_quantity, scale_quantity
from commodex.instruments.base.serialisation import canonicalise, from_bytes, to_bytes
from commodex.instruments.base.types import ObservationRequirement

positive = st.integers(1, 10000)
sample = settings(max_examples=15, deadline=None)


def instrument(**terms):
    return BaseInstrument(
        instrument_id="A", instrument_type="forward", version="1",
        specification_reference={"specification_id": "S", "version": "3"},
        terms=InstrumentTerms(**terms),
    )


@pytest.mark.parametrize("domain", ALL_DIRECTION_ENUMS)
@given(positive)
def test_reversal_preserves_domain_and_sign(domain, amount):
    for member in domain:
        opposite = reverse_direction(member)
        assert reverse_direction(opposite) is member
        assert to_signed_quantity(amount, opposite) == -to_signed_quantity(amount, member)


@sample
@given(positive, positive, st.integers(-500, 500))
def test_exact_scaling_unit_equivalence_and_gross(lot, count, price):
    source = FixedQuantity(amount=Decimal(lot), unit="tonne")
    scaled = scale_quantity(source, count).resolve()
    assert source.amount == lot
    kg = convert_quantity(scaled, "kg")
    assert kg.amount == lot * count * 1000
    params = dict(reference_price=price, price_unit="USD/tonne", currency="USD")
    n = calculate_notional(kg, **params)
    assert n.amount == calculate_notional(scaled, **params).amount == abs(price) * lot * count
    assert calculate_gross_notional([n]).amount >= 0


@sample
@given(positive, positive)
def test_additive_exposures(a, b):
    ref = UnderlyingReference(reference_id="OIL", commodity_id="CRUDE_OIL")
    items = [InstrumentExposure(underlying_reference=ref, quantity_amount=x, unit="bbl") for x in (a, b)]
    total, = aggregate_compatible_exposures(items)
    assert total.quantity_amount == a + b


@sample
@given(st.dictionaries(st.sampled_from(["a", "b", "c"]), positive))
def test_wire_and_mapping_order(values):
    source = instrument(parameters=values)
    other = instrument(parameters=dict(reversed(list(values.items()))))
    assert canonicalise(from_bytes(to_bytes(source))) == canonicalise(source)
    assert other.fingerprint() == source.fingerprint()


@sample
@given(positive)
def test_dependency_order_and_live_observations(price):
    item = instrument(observation_requirements=(
        ObservationRequirement(observation_id="OBS", reference_id="P", observation_type="terminal_price"),
    ))
    providers = {"specification": {"S": {"version": "3"}},
                 "observation": {"P": {"version": "1", "value": price}}}
    before = item.fingerprint()
    digest = fingerprint_dependencies(resolve_dependencies(item, providers=providers))
    providers["observation"]["P"]["value"] += 1
    after = resolve_dependencies(item, providers=dict(reversed(list(providers.items()))))
    assert fingerprint_dependencies(after) == digest
    assert item.fingerprint() == before


@sample
@given(st.integers(2, 14))
def test_retrospective_revision_is_unknown_before_recording(day):
    def march(d):
        return datetime(2027, 3, d, tzinfo=timezone.utc)

    store = versioning.InstrumentVersionStore()
    original = instrument()
    first = versioning.create_instrument_version(store, original, recorded_at=march(1))
    amended = versioning.revise_instrument(first, "2", terms=replace(
        original.terms, maturity_date=march(30).date()))
    versioning.supersede_instrument_version(store, "1", amended, effective_from=march(2).date(),
                                            recorded_at=march(15), reason="extension")
    assert versioning.resolve_version_as_of(store, "A", march(day).date(), march(day)) == first


@sample
@given(positive)
def test_unknown_and_invalid_are_never_accepted(limit):
    constraint = InstrumentConstraint(constraint_id="limit", constraint_type="inventory",
                                      target_reference="stored", upper_bound=limit, unit="MWh")
    assert evaluate_constraint(constraint, values={}).status is ConstraintEvaluationStatus.INDETERMINATE
    assert not validate_complete({"quantity": -limit}).is_valid
