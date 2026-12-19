"""Instrument interchange, canonical identity and safe reconstruction."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
import hashlib
import json

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.base import serialisation as wire
from commodex.instruments.base.base import BaseInstrument, CompositeInstrument, CustomInstrument
from commodex.instruments.base.enums import InstrumentType
from commodex.instruments.base.exceptions import (
    CircularInstrumentCompositionError, InstrumentSerialisationError, InstrumentVersionError,
)
from commodex.instruments.base.normalisation import normalise_instrument
from commodex.instruments.base.quantity import FixedQuantity, RateQuantity
from commodex.instruments.base.terms import PricingTerms
from commodex.instruments.base.types import (
    InstrumentCompositionResult, InstrumentLeg, InstrumentMetadata, InstrumentQuantity,
    InstrumentReference, InstrumentTerms, SpecificationReference, UnderlyingReference,
)


def definition(name="OIL", **terms):
    return BaseInstrument(
        instrument_id=name, instrument_type="forward", version="2.01",
        specification_reference=SpecificationReference(specification_id="OIL.SPEC", version="3"),
        terms=InstrumentTerms(**terms), metadata=InstrumentMetadata(description="Café"),
    )


def composite(name, *items):
    return CompositeInstrument(
        instrument_id=name, instrument_type="spread", version="1",
        specification_reference=items[0].specification_reference, terms=InstrumentTerms(),
        components=items, component_weights=(Fraction(1, 7), Decimal("-2.00")),
    )


def test_exact_leg_and_terms_roundtrip():
    amount = Decimal("11000000000000000000.1234567891011121314151617181900")
    quantity = InstrumentQuantity(quantity=amount, unit="bbl", multiplier=Fraction(3, 7))
    reference = InstrumentReference(instrument_id="NY", version="7")
    legs = (
        InstrumentLeg(leg_id="Z", direction="short", ratio=Fraction(2, 3),
                      quantity=quantity, instrument_reference=reference),
        InstrumentLeg(leg_id="A", direction="long", ratio=Decimal("0.2500")),
    )
    item = definition(legs=legs, quantity_definition=quantity,
                      pricing=PricingTerms(fixed_price=-amount, quotation_unit="USD/bbl"))
    assert wire.deserialise_leg(wire.serialise_leg(legs[0])) == legs[0]
    assert wire.deserialise_terms(wire.serialise_terms(item.terms)) == item.terms
    assert wire.from_dict(item.to_dict()) == item
    restored = wire.deserialise_instrument(wire.to_bytes(item))
    assert restored == item
    assert [leg.leg_id for leg in restored.terms.legs] == ["Z", "A"]
    assert restored.terms.legs[0].ratio == Fraction(2, 3)
    assert restored.terms.legs[0].quantity.quantity.as_tuple() == amount.as_tuple()
    assert restored.terms.quantity_definition.physical_quantity is not None
    assert restored.terms.legs[0].instrument_reference.version == "7"
    assert wire.to_json(item, canonical=True) == wire.canonicalise(wire.to_dict(item))
    assert hashlib.sha256(wire.to_bytes(item)).hexdigest() == wire.fingerprint(item) == item.fingerprint()
    assert wire.fingerprint(definition(legs=legs)) != wire.fingerprint(definition(legs=legs[::-1]))


def test_nested_builtins_and_results():
    a = definition("A", quantity=FixedQuantity(unit="tonne", quantity_per_lot=25))
    b = CustomInstrument(
        instrument_id="B", version="4", specification_reference=a.specification_reference,
        instrument_type="custom", terms=InstrumentTerms(), custom_type_name="custom",
        custom_attributes={"strike": Decimal("-2.50")},
    )
    nested = composite("N", composite("S", a, b), a)
    assert wire.deserialise_composition(wire.serialise_composition(nested)) == nested
    result = InstrumentCompositionResult(instrument=nested, component_ids=("S", "A"),
                                         weights=nested.component_weights)
    assert wire.from_json(wire.to_json(result)) == result
    assert wire.from_jsonl(wire.to_jsonl([a, b, nested])) == (a, b, nested)
    with pytest.raises(InstrumentSerialisationError, match="line 2"):
        wire.from_json_lines(wire.to_json_lines([a]) + "{bad}")


def test_delivery_period_quantity():
    period = DeliveryPeriod(interval=DateRange(date(2027, 3, 1), date(2027, 4, 1)))
    item = definition(quantity=RateQuantity(
        unit="MWh", rate_unit="MW", rate_per_contract=Decimal("1.025"), delivery_period=period))
    assert wire.from_bytes(wire.to_bytes(item)) == item


def test_physical_quantity_keeps_location():
    physical = PhysicalQuantity(Decimal("10.2500"), "tonne", location="W1", commodity_id="CU")
    item = definition(quantity_definition=InstrumentQuantity(quantity=physical))
    result = wire.from_json(wire.to_json(item))
    assert result.terms.quantity_definition.physical_quantity == physical
    payload = wire.to_dict(item)
    normalised = normalise_instrument(payload).instrument
    assert normalised.terms.quantity_definition.physical_quantity.location == "W1"
    payload["terms"]["quantity_definition"]["physical_quantity"]["m"] = "20"
    with pytest.raises(InstrumentSerialisationError, match="conflicts"):
        wire.from_dict(payload)


def test_json_lines_cross_references_and_term_tags():
    a, b = (replace(definition(name), underlying_references=(
        UnderlyingReference(reference_id=other, instrument_id=other),
    )) for name, other in (("A", "B"), ("B", "A")))
    with pytest.raises(CircularInstrumentCompositionError):
        wire.from_json_lines(wire.to_json_lines([a, b]))
    raw = wire.to_dict(definition(pricing=PricingTerms(fixed_price=Decimal("-1.25"))))
    raw["terms"]["pricing"]["__term_type__"] = "delivery_terms"
    with pytest.raises(InstrumentSerialisationError, match="term type"):
        wire.from_dict(raw)


def test_snapshot():
    item = definition(parameters={"factor": Fraction(1, 9)})
    snapshot = wire.to_snapshot(item, effective_date=date(2027, 3, 1),
                                as_of=datetime(2027, 3, 10, tzinfo=timezone.utc))
    assert snapshot.fingerprint.digest == item.fingerprint()
    restored = wire.from_json(wire.to_json(snapshot))
    assert restored == snapshot
    assert wire.from_snapshot(restored) == item
    with pytest.raises(InstrumentSerialisationError, match="identity"):
        wire.from_snapshot(replace(snapshot, version="updated"))
    raw = wire.to_dict(snapshot)
    raw["payload"]["payload"]["version"] = "updated"
    with pytest.raises(InstrumentSerialisationError, match="fingerprint"):
        wire.from_dict(raw)


def test_explicit_migration_only():
    original = wire.to_dict(definition())
    old = {**original, "schema_version": "test-v0"}
    with pytest.raises(InstrumentVersionError):
        wire.from_dict(old)
    with pytest.raises(InstrumentVersionError):
        wire.migrate_payload(old)
    wire.register_migration("test-v0", wire.SCHEMA_VERSION,
                            lambda d: {**d, "schema_version": wire.SCHEMA_VERSION})
    with pytest.raises(InstrumentVersionError):
        wire.from_dict(old)
    assert wire.from_dict(wire.migrate_payload(old)) == definition()
    assert old["schema_version"] == "test-v0"


def test_hostile_payloads():
    item = definition()
    raw = item.to_dict()
    raw["version"] = "changed"
    with pytest.raises(InstrumentSerialisationError, match="fingerprint"):
        wire.from_dict(raw)
    nested = wire.to_dict(composite("PAIR", item, definition("B")))
    nested["components"][0]["instrument_class"] = "os.system"
    with pytest.raises(InstrumentSerialisationError, match="Unregistered"):
        wire.from_dict(nested)
    for data in ({"__type__": "pickle"}, {"__dataclass__": "unknown"},
                 {"__type__": "fraction", "numerator": 1.5, "denominator": 1}):
        raw = wire.to_dict(item)
        raw["terms"]["parameters"] = {"test": data}
        with pytest.raises(InstrumentSerialisationError):
            wire.from_dict(raw)
    with pytest.raises(InstrumentSerialisationError, match="Duplicate"):
        wire.from_json('{"version":"a","version":"b"}')
    with pytest.raises(InstrumentSerialisationError):
        wire.from_json('{"value": NaN}')
    cycle = {}
    cycle["nested"] = cycle
    with pytest.raises(CircularInstrumentCompositionError):
        wire.from_dict(cycle)
    ref = UnderlyingReference(reference_id="REF", instrument_id="OIL")
    with pytest.raises(CircularInstrumentCompositionError):
        wire.to_dict(replace(item, underlying_references=(ref,)))


def test_registered_external_codec_only():
    @dataclass(frozen=True)
    class External:
        instrument_id: str
        strike: Decimal
        version = "1"
        instrument_type = InstrumentType.CUSTOM

        def get_terms(self):
            return InstrumentTerms()

    class Codec:
        type_tag = "tests:external"

        def encode(self, item):
            return {"id": item.instrument_id, "strike": item.strike}

        def decode(self, payload):
            return External(payload["id"], payload["strike"])

    item = External("X", Decimal("0.0100000000000000000000001"))
    with pytest.raises(InstrumentSerialisationError):
        wire.to_dict(item)
    wire.register_instrument_codec(External, Codec())
    assert wire.from_json(wire.to_json(item)) == item
    raw = json.loads(wire.to_json(item))
    raw["instrument_id"] = "Y"
    with pytest.raises(InstrumentSerialisationError, match="identity"):
        wire.from_dict(raw)
    with pytest.raises(InstrumentSerialisationError, match="registered"):
        wire.register_instrument_codec(External, Codec())
