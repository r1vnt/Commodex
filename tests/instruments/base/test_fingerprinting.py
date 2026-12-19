from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from commodex.instruments.base import fingerprinting as fp
from commodex.instruments.base import serialisation as wire
from commodex.instruments.base.base import BaseInstrument, CompositeInstrument
from commodex.instruments.base.contract import InstrumentContract
from commodex.instruments.base.dependencies import resolve_dependencies
from commodex.instruments.base.exceptions import InstrumentSerialisationError, MissingInstrumentDependencyError
from commodex.instruments.base.terms import PricingTerms
from commodex.instruments.base.types import (
    CalendarReference, InstrumentDependency, InstrumentFingerprint, InstrumentLeg,
    InstrumentMetadata, InstrumentReference, InstrumentTerms, ObservationReference, ObservationRequirement,
    SpecificationReference,
)


def forward(**terms):
    return BaseInstrument(
        instrument_id="OIL.27", instrument_type="forward", version="2", contract_id="A",
        specification_reference=SpecificationReference(specification_id="S", version="3"),
        terms=InstrumentTerms(**terms), metadata=InstrumentMetadata(display_name="OTC crude"),
    )


def test_definition_identity_and_metadata():
    a = forward()
    b = replace(a, instrument_id="OTHER", contract_id="B", version="4",
                external_identifiers={"vendor": "alias"}, metadata=InstrumentMetadata(display_name="Crude"))
    assert fp.is_economically_equivalent(a, b)
    assert not fp.is_definition_equivalent(a, b)
    assert fp.fingerprint_metadata(a.metadata) != fp.fingerprint_metadata(b.metadata)
    assert fp.is_definition_equivalent(a, wire.from_bytes(wire.to_bytes(a)))
    assert not fp.is_economically_equivalent(a, replace(a, specification_reference=replace(
        a.specification_reference, version="4")))
    contract = InstrumentContract(contract_id="A", formation_date=date(2027, 1, 1), terms=a.terms,
                                  instrument_reference=InstrumentReference(instrument_id="X", version="2"))
    other = replace(contract, contract_id="B")
    assert fp.is_economically_equivalent(contract, other)
    assert not fp.is_definition_equivalent(contract, other)


def test_ordered_legs_direction_and_components():
    a = InstrumentLeg(leg_id="A", direction="short", ratio=Fraction(2, 3),
                      instrument_reference=InstrumentReference(instrument_id="F", version="1"))
    b = InstrumentLeg(leg_id="B", direction="long")
    left = forward(legs=(a, b))
    right = forward(legs=(b, a))
    assert fp.fingerprint_legs((a, b)) != fp.fingerprint_legs((b, a))
    assert not fp.is_economically_equivalent(left, right)
    assert not fp.is_economically_equivalent(left, forward(legs=(replace(a, direction="long"), b)))
    updated = replace(a, instrument_reference=replace(a.instrument_reference, version="2"))
    assert fp.fingerprint_legs((a, b)) != fp.fingerprint_legs((updated, b))
    right = replace(right, instrument_id="RIGHT")
    pair = CompositeInstrument(
        instrument_id="PAIR", instrument_type="spread", version="1", terms=InstrumentTerms(),
        specification_reference=left.specification_reference, components=(left, right),
    )
    assert not fp.is_economically_equivalent(pair, replace(pair, components=(right, left)))
    assert fp.is_economically_equivalent(pair, replace(pair, components=(replace(left, metadata=None), right)))


def test_decimal_scale_and_precision_are_context_independent():
    def item(price):
        return forward(pricing=PricingTerms(fixed_price=Decimal(price)))

    a = item("-12345678901234567890.00000000000000001")
    b = item("-12345678901234567890.0000000000000000100")
    c = item("-12345678901234567890.00000000000000002")
    expected = fp.fingerprint_terms(a.terms)
    with localcontext() as ctx:
        ctx.prec = 4
        assert fp.fingerprint_terms(b.terms) == expected
        assert not fp.is_economically_equivalent(a, c)
        assert fp.is_economically_equivalent(a, b)
        assert not fp.is_definition_equivalent(a, b)


def test_unordered_collections_and_volatile_values():
    calendars = (CalendarReference(calendar_id="Z", version="3"), CalendarReference(calendar_id="A", version="1"))
    deps = tuple(InstrumentDependency(dependency_id=k, target_id=k, version="1", dependency_type="fx")
                 for k in ("GBP", "EUR"))
    a = replace(forward(calendar_references=calendars, parameters={"observed_value": 5, "rate": 10}),
                dependencies=deps)
    b = replace(forward(calendar_references=calendars[::-1], parameters={"rate": 10, "observed_value": 0}),
                dependencies=deps[::-1])
    assert fp.is_definition_equivalent(a, b)
    assert fp.is_economically_equivalent(a, b)
    assert fp.fingerprint_terms(a.terms) == fp.fingerprint_terms(b.terms)
    assert not fp.is_definition_equivalent(a, replace(b, terms=replace(b.terms, parameters={"rate": 11})))


def test_dependency_identity_uses_versions_not_observations():
    requirement = ObservationRequirement(observation_id="OBS", reference_id="P", observation_type="terminal_price")
    item = forward(observation_requirements=(requirement,))

    def resolved(value, version):
        return resolve_dependencies(item, providers={
            "specification": {"S": {"version": "3"}},
            "observation": {"P": {"version": version, "value": value}},
        })

    digest = fp.fingerprint_dependencies(resolved(1, "v1"))
    assert digest == fp.fingerprint_dependencies(resolved(0, "v1"))
    assert digest != fp.fingerprint_dependencies(resolved(1, "v2"))
    with pytest.raises(MissingInstrumentDependencyError):
        fp.fingerprint_dependencies(resolve_dependencies(item))
    assert fp.fingerprint_dependencies(forward()) != fp.fingerprint_dependencies(
        replace(item, specification_reference=SpecificationReference(specification_id="S", version="4")))


def test_snapshot_environment_and_integrity():
    snapshot = wire.to_snapshot(forward(), as_of="2027-01-01T00:00:00Z",
                                metadata=InstrumentMetadata(provider_version="3"))
    digest = fp.fingerprint_snapshot(snapshot)
    assert digest == fp.fingerprint_snapshot(replace(snapshot, snapshot_id="copy", captured_at="2027-02-01T00:00:00Z"))
    assert digest != fp.fingerprint_snapshot(replace(snapshot, as_of="2027-02-01T00:00:00Z"))
    assert digest != fp.fingerprint_snapshot(replace(snapshot, metadata=InstrumentMetadata(provider_version="4")))
    with pytest.raises(InstrumentSerialisationError):
        fp.fingerprint_snapshot(replace(snapshot, payload={**snapshot.payload, "version": "bad"}))


def test_digest_domains_and_versions_are_explicit():
    value = fp.fingerprint_instrument(forward())
    assert len(value.digest) == 64 and value.algorithm == "sha256"
    assert value.kind == "definition"
    assert fp.compare_fingerprints(value, InstrumentFingerprint.from_dict(value.to_dict()))
    assert not fp.compare_fingerprints(value, replace(value, canonicalisation_version="future"))
    assert not fp.compare_fingerprints(value, replace(value, kind="metadata"))
    assert not fp.compare_fingerprints(value, InstrumentFingerprint(digest=value.digest))


def test_versioned_observation_and_calendar_bindings():
    def pinned(obs_version, cal_version):
        reference = ObservationReference(observation_id="P", version=obs_version)
        requirement = ObservationRequirement(observation_id="R", observation_type="terminal_price",
                                             calendar_id="A", observation_reference=reference)
        return fp.fingerprint_dependencies(forward(
            observation_requirements=(requirement,),
            calendar_references=(CalendarReference(calendar_id="A", version=cal_version),),
        ))

    assert pinned("1", "2") != pinned("2", "2")
    assert pinned("1", "2") != pinned("1", "3")


def test_v1_leg_digest_vector():
    leg = InstrumentLeg(leg_id="B", direction="short", ratio=Fraction(1, 3))
    result = fp.fingerprint_legs([leg])
    assert result.canonicalisation_version == "1"
    assert result.digest == "14a4c78453ca0336cbe592fb3bd3d87d91013a0dc02778752b1be38fe12b183c"
