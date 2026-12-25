"""Section 28: normalisation, serialisation, versioning, fingerprinting, batch and metadata."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.instruments.base.enums import VerificationStatus
from commodex.instruments.forwards import (
    CommodityReference,
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardError,
    ForwardInstrument,
    ForwardQuantityTerms,
    ForwardSerialisationError,
    ForwardSettlementTerms,
    PartyReference,
    SpecificationReference,
)
from commodex.instruments.forwards import batch as b
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import fingerprinting as fp
from commodex.instruments.forwards import metadata as md
from commodex.instruments.forwards import normalisation as nz
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards import serialisation as ser
from commodex.instruments.forwards import structures as st
from commodex.instruments.forwards import versioning as ver
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
)

TRADE = date(2027, 1, 4)
AS_OF = datetime(2027, 1, 15, tzinfo=UTC)
LATE = datetime(2027, 2, 5, tzinfo=UTC)
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}
PARTIES = {"buyer": PartyReference(party_id="BUYER"), "seller": PartyReference(party_id="SELLER"),
           "payment_date": date(2027, 3, 10)}
A = c.PriceFixing(name="A", reference=ObservableReference(observable_id="BRENT"),
                  key=ObservationKey(observation_date=date(2027, 1, 29)))


def instrument(pricing, *, quantity=1000, unit="bbl", iid="F1", commodity="OIL"):
    return ForwardInstrument(
        instrument_id=iid, commodity=CommodityReference(commodity_id=commodity),
        specification=SpecificationReference(specification_id="SPEC"), trade_date=TRADE,
        quantity_terms=ForwardQuantityTerms(quantity=quantity, unit=unit), pricing_terms=pricing,
        delivery_terms=ForwardDeliveryTerms(delivery_start=date(2027, 2, 1), delivery_end=date(2027, 2, 28)),
        settlement_terms=ForwardSettlementTerms(settlement_method="physical", settlement_currency="USD"),
        maturity_date=date(2027, 2, 28),
    )


def fixed(price=75, direction="buy", quote=QUOTE, **kw):
    return c.deliverable(instrument(p.fixed_price(price, **quote), **kw), direction=direction)


def floating(iid="FL"):
    return c.deliverable(instrument(p.differential_price(A, 2, **QUOTE), iid=iid), direction="buy")


def observed(price):
    return Observation(observation_id="A", observable_reference=A.reference, observation_key=A.key,
                       value=ObservationValue(value_type="decimal", value=D(price), unit="USD/bbl", currency="USD"),
                       published_at=datetime(2027, 1, 30, tzinfo=UTC), status="final")


class TestNormalisation:
    def test_spelling_only_and_idempotent(self) -> None:
        messy = c.deliverable(instrument(p.fixed_price(75, currency="USD", quotation_unit="USD / tonne"),
                                         unit="tonne"), direction="buy")
        clean = nz.normalise_contract(messy)
        pricing = clean.instrument.pricing_terms
        assert (pricing.currency, pricing.quotation_unit) == ("USD", "USD / mt")  # the shared Base spelling
        assert clean.instrument.quantity_terms.unit == "mt" and clean.instrument.quantity_terms.quantity == 1000
        assert pricing.fixed_price == 75  # never rescaled
        assert nz.normalise_contract(clean) == clean
        assert nz.normalise_quotation_unit("eur/tonne") == "EUR / mt"
        with pytest.raises(Exception, match="not in"):
            nz.normalise_quotation_unit("EUR/MWh", "USD")


class TestSerialisation:
    def test_lossless_round_trips(self) -> None:
        resolution = resolve_forward(floating(), ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES))
        legs = st.multi_leg("PKG", [
            st.StructureLeg(leg_id="BUY", contract=fixed(iid="F1"), **{k: PARTIES[k] for k in ("buyer", "seller")}),
            st.StructureLeg(leg_id="SELL", contract=fixed(80, "sell", iid="F2"), buyer=PartyReference(party_id="M"),
                            seller=PARTIES["buyer"])])
        for value in (fixed(), floating(), resolution, legs):
            text = ser.to_json(value)
            assert ser.from_json(text) == value
            assert ser.to_json(ser.from_json(text)) == text  # deterministic
            assert ser.from_dict(ser.to_dict(value)) == value
        back = ser.from_json(ser.to_json(resolution))
        assert isinstance(back.pricing.differential, D) and back.as_of == resolution.as_of

    def test_tampering_and_unsupported_values_are_rejected(self) -> None:
        text = ser.to_json(fixed())
        with pytest.raises(ForwardSerialisationError):
            ser.from_json(text.replace('"75"', '"76"'))
        with pytest.raises(ForwardSerialisationError):
            ser.to_json(object())

    def test_schema_migration_chain(self, monkeypatch) -> None:
        monkeypatch.setattr(ver, "SCHEMA", ver.SchemaMigrations(ver.SCHEMA_VERSION, family="forward",
                                                                error=ForwardSerialisationError))
        tag = "commodex.instruments.forwards.results.diagnostics.Diagnostic"
        old = ("forwards/0", ("record", tag, {"code": "c", "text": "m", "component": "x"}), "")
        rename = ver.rename_record_fields(tag, {"text": "message"})
        ver.register_migration("forwards/0", "forwards/1", lambda d: ("forwards/1", rename(d[1]), d[2]))
        assert ver.migrate_document(old)[1][2]["message"] == "m"
        with pytest.raises(ForwardSerialisationError, match="loop"):
            ver.register_migration("forwards/1", "forwards/0", lambda d: d)
        with pytest.raises(ForwardSerialisationError, match="Unsupported"):
            ver.migrate_document(("forwards/9", (), ""))


class TestFingerprints:
    def test_definition_result_and_economic_identity(self) -> None:
        one, two = fixed(), fixed()
        assert fp.fingerprint_forward(one) == fp.fingerprint_forward(two)
        assert fp.fingerprint_forward(fixed(76)) != fp.fingerprint_forward(one)
        rebooked = replace(one.instrument, instrument_id="OTHER-BOOKING", version=3,
                           metadata=md.forward_metadata(source=md.SourceReference(system="ETRM", record_id="9")))
        assert fp.economic_identity(rebooked) == fp.economic_identity(one.instrument)
        assert fp.fingerprint_forward(rebooked) != fp.fingerprint_forward(one.instrument)
        assert fp.economic_identity(fixed(76).instrument) != fp.economic_identity(one.instrument)
        r1 = resolve_forward(one, ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES))
        r2 = resolve_forward(two, ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES))
        assert fp.fingerprint_result(r1) == fp.fingerprint_result(r2)


class TestMetadata:
    def test_source_and_confirmation_round_trip(self) -> None:
        confirmation = md.ConfirmationReference(confirmation_id="CONF-7", confirmed_at=datetime(2027, 1, 5, tzinfo=UTC),
                                                confirmed_by="ops", method="platform")
        meta = md.forward_metadata(source=md.SourceReference(system="ETRM", record_id="T-1", version="2"),
                                   confirmation=confirmation)
        provenance = md.provenance_of(replace(fixed().instrument, metadata=meta))
        assert provenance.confirmed and provenance.confirmation == confirmation
        assert provenance.source.key == "ETRM:T-1@2"
        assert provenance.verification is VerificationStatus.INDEPENDENTLY_VERIFIED
        assert not md.provenance_of(fixed()).confirmed


class TestBatch:
    def sources(self):
        return [fixed(iid="F1"), fixed(80, "sell", iid="F2"), floating("FL"),
                fixed(500, iid="T1", unit="t", quote={"currency": "USD", "quotation_unit": "USD/t"})]

    def test_batch_equals_independent_resolution(self) -> None:
        context = ForwardContext(as_of=AS_OF)
        inputs = ResolutionInputs(**PARTIES)
        items = b.resolve_forwards(self.sources(), context, inputs=inputs, workers=3, chunk_size=2)
        assert [i.key for i in items] == ["F1", "F2", "FL", "T1"]  # input order, even with threads
        for item, source in zip(items, self.sources(), strict=True):
            alone = resolve_forward(source, context, inputs)
            assert fp.fingerprint_result(item.result) == fp.fingerprint_result(alone)

    def test_failures_are_recorded_not_raised(self) -> None:
        items = b.resolve_forwards([fixed(), "not a forward"], ForwardContext(as_of=AS_OF),
                                   inputs=ResolutionInputs(**PARTIES))
        assert items[0].ok and not items[1].ok and items[1].key == "#1"
        with pytest.raises(ForwardError):
            b.resolve_forwards(["not a forward"], ForwardContext(as_of=AS_OF), fail_fast=True)

    def test_scenarios_masks_totals_and_numpy(self) -> None:
        scenarios = [b.Scenario("early", ForwardContext(as_of=AS_OF), ResolutionInputs(**PARTIES)),
                     b.Scenario("late", ForwardContext(as_of=LATE),
                                ResolutionInputs(observations=(observed(80),), **PARTIES))]
        grid = b.resolve_scenarios(self.sources()[:3], scenarios)
        assert grid.shape == (2, 3) and grid.instrument_axis == ("F1", "F2", "FL")
        assert grid.mask("balance") == ((False, False, True), (False, False, False))  # FL awaits its fixing early
        early, late = grid.totals("balance").values()
        assert early[1] == ("FL",) and late[1] == ()
        assert all(isinstance(v, D) for v in late[0].values())
        assert late[0]["USD"] - early[0]["USD"] == grid.values("balance")[1][2]
        np = pytest.importorskip("numpy")
        values, mask = grid.to_numpy("balance")
        assert values.dtype == object and isinstance(values[1, 2], D) and mask[0, 2]
        floats, _ = grid.to_numpy("balance", as_float=True)
        assert floats.dtype == np.float64 and np.isnan(floats[0, 2])

    def test_unit_aware_quantities_and_rounding(self) -> None:
        items = b.resolve_forwards(self.sources(), ForwardContext(as_of=AS_OF), inputs=ResolutionInputs(**PARTIES))
        with pytest.raises(Exception, match="Cannot convert"):  # tonnes and barrels never add up
            b.aggregate_quantities(items, unit="bbl")
        barrels = [i for i in items if i.key != "T1"]
        total, = b.aggregate_quantities(barrels, unit="m^3")
        assert total.total == D("476.961884784") and isinstance(total.total, D)  # exact factor, no float noise
        net, = b.aggregate_quantities(barrels, signed=True)
        assert (net.unit, net.total) == ("bbl", D(1000))  # 1000 + 1000 - 1000
        totals, _ = b.money_totals(barrels, round_to_currency=True)
        assert totals["USD"].as_tuple().exponent == -2
        assert b.conversion_factor("bbl", "gal") == 42


class TestSectionChoiceChanges:
    def test_exact_unit_factors(self) -> None:
        from fractions import Fraction

        assert b.exact_factor("bbl", "gallon_petroleum") == 42
        there, back = b.exact_factor("bbl", "meter ** 3"), b.exact_factor("meter ** 3", "bbl")
        assert there * back == 1 and isinstance(there, Fraction)
        assert b.conversion_factor("bbl", "meter ** 3") == D("0.158987294928")
        assert b.exact_factor("megawatt_hour", "MMBtu_it") * b.exact_factor("MMBtu_it", "megawatt_hour") == 1

    def test_display_forms_leave_stored_quotations_alone(self) -> None:
        assert nz.normalise_quotation_unit("USD/t") == "USD / mt"
        assert nz.display_quotation("USD / mt") == "USD/t"
        assert nz.display_quotation(nz.normalise_quotation_unit("EUR/MWh")) == "EUR/MWh"
        assert nz.display_unit("oil_barrel") == "bbl"
        with pytest.raises(ForwardError):
            nz.display_quotation("USD")

    def test_only_commodex_records_are_restored(self) -> None:
        forged = (ser.SCHEMA_VERSION, ("record", "subprocess.Popen", {"args": "calc"}))
        from commodex.core.calendar import serialisation as calendar
        from commodex.instruments.base.support import serialisation as shared

        document = calendar.dumps((*forged, shared._digest(forged[1])))
        with pytest.raises(ForwardSerialisationError):
            ser.from_json(document)

    def test_economic_identity_options(self) -> None:
        buy, sell = fixed(direction="buy"), fixed(direction="sell")
        assert fp.economic_identity(buy) != fp.economic_identity(sell)
        assert fp.economic_identity(buy) == fp.economic_identity(fixed(direction="buy"))
        other_id = replace(buy.instrument, instrument_id="OTHER")
        assert fp.economic_identity(other_id) == fp.economic_identity(buy.instrument)
        assert fp.economic_identity(other_id, include=("instrument_id",)) != fp.economic_identity(
            buy.instrument, include=("instrument_id",))
        later = replace(buy.instrument, version=4)
        assert fp.economic_identity(later, ignore=("instrument_id",)) != fp.economic_identity(
            buy.instrument, ignore=("instrument_id",))  # version now counts
        with pytest.raises(ForwardError, match="booking"):
            fp.economic_identity(buy.instrument, ignore=("pricing_terms",))
