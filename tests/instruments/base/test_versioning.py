from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

import commodex
from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base import versioning as v
from commodex.instruments.base.base import BaseInstrument
from commodex.instruments.base.exceptions import InstrumentVersionError
from commodex.instruments.base.serialisation import SCHEMA_VERSION, from_bytes, to_bytes
from commodex.instruments.base.terms import PricingTerms
from commodex.instruments.base.types import (
    CalendarReference, InstrumentLeg, InstrumentMetadata, InstrumentQuantity,
    InstrumentReference, InstrumentTerms, PartyReference, SpecificationReference,
)
from commodex.instruments.lifecycle.types import LifecycleReference


def march(day):
    return datetime(2027, 3, day, tzinfo=timezone.utc)


def definition():
    return BaseInstrument(
        instrument_id="OIL", instrument_type="forward", version="v9",
        specification_reference=SpecificationReference(specification_id="SPEC", version="3"),
        lifecycle_reference=LifecycleReference(lifecycle_id="LC", version="5"),
        metadata=InstrumentMetadata(description="Crude", provider_id="P"),
        terms=InstrumentTerms(
            maturity_date=date(2027, 12, 1),
            quantity_definition=InstrumentQuantity(quantity=100, unit="bbl", lot_size=10),
            pricing=PricingTerms(fixed_price=Decimal("-1.25")),
            parties=(PartyReference(party_id="old"),),
            calendar_references=(CalendarReference(calendar_id="CAL"),),
            convention_references=(ConventionReference(convention_id="CONV"),),
        ),
    )


def test_independent_versions_and_immutable_pins():
    item = definition()
    leg = InstrumentLeg(leg_id="L", instrument_reference=InstrumentReference(instrument_id="FUT"))
    item = replace(item, terms=replace(item.terms, legs=(leg,)))
    pinned = v.pin_dependencies(item, {"calendar:CAL": "2", "CONV": "4", "instrument:FUT": "new"})
    assert pinned.terms.legs[0].instrument_reference.version == "new"
    assert item.terms.calendar_references[0].version is None
    assert item.terms.convention_references[0].version is None
    record = v.create_instrument_version(v.InstrumentVersionStore(), pinned, recorded_at=march(1),
                                         contract_revision="c7", provider_version="source12")
    assert record.version == "v9"
    assert record.specification_version == "3"
    assert record.lifecycle_version == "5"
    assert record.calendar_versions == {"CAL": "2"}
    assert record.convention_versions == {"CONV": "4"}
    assert record.contract_revision == "c7"
    assert record.provider_version == "source12"
    assert record.schema_version == SCHEMA_VERSION
    assert record.package_version == commodex.__version__
    with pytest.raises(InstrumentVersionError, match="Conflicting"):
        v.pin_dependencies(pinned, {"SPEC": "other"})
    with pytest.raises(InstrumentVersionError, match="Unknown"):
        v.pin_dependencies(pinned, {"missing": "1"})


def test_knowledge_time_and_historical_snapshot():
    store = v.InstrumentVersionStore()
    item = definition()
    first = v.create_instrument_version(store, item, recorded_at=march(1), provider_version="p1")
    changed = v.revise_instrument(first, "v10", terms=replace(item.terms, maturity_date=date(2028, 1, 1)))
    second = v.supersede_instrument_version(
        store, "v9", changed, effective_from=march(5).date(), published_at=march(15),
        recorded_at=march(16), contract_revision="C2", reason="extension",
    )
    day = march(10).date()
    assert v.list_instrument_versions(store, "OIL") == (first, second)
    assert v.get_instrument_version(store, "OIL", "v9") is first
    assert v.resolve_effective_version(store, "OIL", march(4).date()) == first
    assert v.resolve_effective_version(store, "OIL", march(5).date()) == second
    assert v.resolve_version_as_of(store, "OIL", day, march(10)) == first
    assert v.resolve_version_as_of(store, "OIL", day, march(15)) == first
    assert v.resolve_version_as_of(store, "OIL", day, march(16)) == second
    assert second.revision.previous_fingerprint == first.revision.new_fingerprint
    assert second.supersedes == first.version
    assert second.specification_version == first.specification_version
    assert second.revision.changes["terms.maturity_date"]["kind"] == "contractual_amendment"
    assert store.resolve("OIL", effective_date=day, as_of=march(10)) == item
    with pytest.raises(InstrumentVersionError):
        store.resolve("OIL", version="v10", as_of=march(10))
    snapshot = v.create_instrument_snapshot(store, instrument_id="OIL", effective_date=day, as_of=march(10))
    assert snapshot.metadata.attributes["provider_version"] == "p1"
    assert v.restore_instrument_snapshot(from_bytes(to_bytes(snapshot))) == item
    with pytest.raises(InstrumentVersionError):
        v.create_instrument_snapshot(second, as_of=march(15))


def test_revision_classification():
    item = definition()
    terms = replace(item.terms, parties=(PartyReference(party_id="new"),),
                    pricing=PricingTerms(fixed_price=Decimal("0")),
                    quantity_definition=replace(item.terms.quantity_definition, lot_size=20))
    updated = v.revise_instrument(item, "r2", terms=terms, external_identifiers={"venue": "CL"},
                                  metadata=InstrumentMetadata(description="Crude oil"))
    changes = v.get_instrument_changes(item, updated)
    assert changes["metadata.description"]["kind"] == "metadata"
    assert changes["external_identifiers.venue"]["kind"] == "identifier_mapping"
    assert changes["terms.quantity_definition.lot_size"]["kind"] == "economic_definition"
    assert changes["terms.pricing.fixed_price"]["kind"] == "contractual_amendment"
    assert changes["terms.parties[0].party_id"]["kind"] == "novation"
    assert v.compare_instrument_versions(item, updated).changes == changes
    assert item.terms.pricing.fixed_price == Decimal("-1.25")


def test_no_live_state_revisions():
    item = definition()
    for changes in ({}, {"current_market_price": 3}, {"benchmark_observation": 10},
                    {"terms": replace(item.terms, parameters={"observed_value": 5})}):
        with pytest.raises(InstrumentVersionError):
            v.revise_instrument(item, "v10", **changes)


def test_append_only_and_half_open_periods():
    store = v.InstrumentVersionStore()
    item = definition()
    first = store.register_version(item, effective_to=march(15).date(), recorded_at=march(1))
    with pytest.raises(InstrumentVersionError, match="Duplicate"):
        store.register_version(item, recorded_at=march(2))
    other = replace(item, version="v10")
    with pytest.raises(InstrumentVersionError, match="overlaps"):
        store.register_version(other, effective_from=march(14).date(), recorded_at=march(2))
    assert store.list_versions("OIL") == (first,)
    second = store.register_version(other, effective_from=march(15).date(), recorded_at=march(2))
    assert v.resolve_effective_version(store, "OIL", march(15).date()) == second


def test_successive_corrections_preserve_earlier_views():
    store = v.InstrumentVersionStore()
    first = store.register_version(definition(), recorded_at=march(1))
    item = v.revise_instrument(first, "second", external_identifiers={"venue": "A"})
    second = v.supersede_instrument_version(
        store, first.version, item, recorded_at=march(6), effective_from=march(3).date(),
    )
    replacement = v.revise_instrument(second, "third", external_identifiers={"venue": "B"})
    with pytest.raises(InstrumentVersionError, match="already superseded"):
        v.supersede_instrument_version(store, first.version, replacement, recorded_at=march(10))
    third = v.supersede_instrument_version(
        store, second.version, replacement, recorded_at=march(10), published_at=march(12),
    )
    day = march(4).date()
    assert v.resolve_version_as_of(store, "OIL", day, march(5)) is first
    assert v.resolve_version_as_of(store, "OIL", day, march(11)) is second
    assert v.resolve_version_as_of(store, "OIL", day, march(12)) is third
    assert v.resolve_effective_version(store, "OIL", march(2).date()) is first
    with pytest.raises(InstrumentVersionError, match="not effective"):
        store.resolve("OIL", version=first.version, effective_date=day)
    assert store.get_version("OIL", first.version) is first


def test_ambiguous_dependency_id_requires_qualifier():
    item = definition()
    item = replace(item, terms=replace(item.terms, calendar_references=(CalendarReference(calendar_id="CONV"),)))
    with pytest.raises(InstrumentVersionError, match="Ambiguous"):
        v.pin_dependencies(item, {"CONV": "1"})
    before = item.fingerprint()
    snapshot = v.create_instrument_snapshot(item, as_of=march(10),
                                            versions={"calendar:CONV": "6", "convention:CONV": "9"})
    result = v.restore_instrument_snapshot(from_bytes(to_bytes(snapshot)))
    assert result.terms.calendar_references[0].version == "6"
    assert result.terms.convention_references[0].version == "9"
    assert item.fingerprint() == before
