"""Section 29: forward reference data (schemas, synthetic examples) and external-data adapters."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from importlib.resources import files

import pytest

from commodex.instruments.base.enums import VerificationStatus
from commodex.instruments.forwards import ForwardContext, ForwardValidationError
from commodex.instruments.forwards.adapters import (
    RECORD_TYPES,
    ForwardRecordProvider,
    adapt_record,
    exposure_to_data,
    get_schema,
    load_record,
)
from commodex.instruments.forwards.references import PartyReference
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.forwards.validation import IssueKind, validate_forward

jsonschema = pytest.importorskip("jsonschema")

ROOT = files("commodex.instruments.forwards").joinpath("reference_data")
SPEC_SCHEMAS = {f"forward_{name}" for name in (
    "product", "contract", "trade", "leg", "convention", "pricing", "quantity", "delivery", "settlement", "strip",
    "flexibility", "election", "amendment", "exposure")}
EXTERNAL = {"otc_confirmation", "broker_record", "etrm_record", "clearing_record", "delivery_schedule",
            "delivery_record", "nomination_record", "curve_assignment"}
FOLDERS = {"outright", "deliverable", "cash_settled", "average_price", "basis", "strips", "flexible", "energy",
           "metals", "agriculture", "industrial", "environmental", "freight"}


def examples():
    for folder in sorted(ROOT.joinpath("examples").iterdir(), key=lambda p: p.name):
        for item in sorted(folder.iterdir(), key=lambda p: p.name):
            yield folder.name, item.name, json.loads(item.read_text(encoding="utf-8"))


def example(folder, kind):
    return json.loads(ROOT.joinpath("examples", folder, f"{kind}.json").read_text(encoding="utf-8"))


def at(day, hour=12):
    return datetime(2027, *day, hour, tzinfo=UTC)


class TestSchemasAndExamples:
    def test_every_schema_is_present_and_valid(self) -> None:
        assert set(RECORD_TYPES) == SPEC_SCHEMAS | EXTERNAL
        ids = set()
        for kind in RECORD_TYPES:
            schema = get_schema(kind)
            jsonschema.Draft202012Validator.check_schema(schema)
            ids.add(schema["$id"])
            assert schema["properties"]["record_type"] == {"const": kind}
        assert len(ids) == len(RECORD_TYPES)
        assert get_schema("forward_contract") is not get_schema("forward_contract")  # independent copies

    def test_every_example_is_synthetic_and_adapts(self) -> None:
        seen_kinds, seen_folders = set(), set()
        for folder, name, payload in examples():
            assert payload["source_type"] == "synthetic" and payload["source_id"].startswith("SYNTHETIC.")
            record = adapt_record(payload)
            assert record.synthetic and name == f"{record.record_type}.json"
            seen_kinds.add(record.record_type)
            seen_folders.add(folder)
            instrument = getattr(record.value, "instrument", getattr(record.value, "amended_terms", None))
            if instrument is not None:  # every definition carries the synthetic label
                assert instrument.metadata.verification_status is VerificationStatus.SYNTHETIC
                assert instrument.metadata.source_type == "synthetic"
        assert seen_kinds == set(RECORD_TYPES) and seen_folders == FOLDERS

    def test_rejections(self) -> None:
        payload = example("outright", "forward_contract")
        with pytest.raises(ForwardValidationError, match="SYNTHETIC"):
            adapt_record({**payload, "source_id": "REAL.DESK"})
        with pytest.raises(ForwardValidationError):
            adapt_record({**payload, "data": {**payload["data"], "unexpected": 1}})
        with pytest.raises(ForwardValidationError):  # exact values must be strings, never floats
            adapt_record({**payload, "data": {**payload["data"], "quantity": {"quantity": 10000.0, "unit": "bbl"}}})
        with pytest.raises(ForwardValidationError, match="Duplicate"):
            load_record('{"record_type": "forward_contract", "record_type": "forward_trade"}')
        with pytest.raises(ForwardValidationError):  # the library's own rules still apply
            bad = json.loads(json.dumps(payload))
            bad["data"]["pricing"]["quotation_unit"] = "EUR/bbl"
            adapt_record(bad)


class TestExternalRecords:
    def test_confirmation_provenance(self) -> None:
        synthetic = adapt_record(example("outright", "otc_confirmation")).value
        assert synthetic.instrument.metadata.verification_status is VerificationStatus.SYNTHETIC
        real = {**example("outright", "otc_confirmation"), "source_type": "external_provider",
                "source_id": "CONFIRMATION.PLATFORM"}
        confirmed = adapt_record(real).value.instrument.metadata
        assert confirmed.verification_status is VerificationStatus.INDEPENDENTLY_VERIFIED
        assert confirmed.external_references["forward.confirmation"] == "SYNTHETIC.CONF.1"

    def test_broker_and_etrm_sources_are_kept(self) -> None:
        broker = adapt_record(example("metals", "broker_record")).value
        assert broker.execution_method == "brokered"
        assert broker.instrument.metadata.external_references["broker_reference"] == "SYN-BRK-42"
        etrm = adapt_record(example("energy", "etrm_record")).value.instrument.metadata
        assert (etrm.provider_id, etrm.source_id, etrm.provider_version) == ("SYNTHETIC.ETRM", "DEAL-0001", "3")

    def test_exposure_round_trip(self) -> None:
        contract = adapt_record(example("outright", "forward_contract")).value
        resolution = resolve_forward(contract, ForwardContext(as_of=at((1, 15))), ResolutionInputs(
            buyer=PartyReference(party_id="B"), seller=PartyReference(party_id="S"),
            payment_date=datetime(2027, 5, 10).date()))
        for item in resolution.exposures:
            payload = {**example("outright", "forward_exposure"), "data": exposure_to_data(item)}
            assert adapt_record(payload).value == item


class TestProvider:
    def provider(self):
        return ForwardRecordProvider([payload for *_, payload in examples()])

    def test_point_in_time_views(self) -> None:
        provider = self.provider()
        contract = provider.get_forward("SYN-OIL-APR27", context=ForwardContext(as_of=at((1, 10))))
        before, after = ForwardContext(as_of=at((4, 1))), ForwardContext(as_of=at((4, 20)))
        assert provider.get_delivery_records(contract, context=before) == ()
        assert len(provider.get_delivery_records(contract, context=after)) == 1
        state, = provider.get_nominations(contract, context=after)
        assert state.nominations[0].nominated_quantity == 5000
        assert provider.get_nominations(contract, context=ForwardContext(as_of=at((3, 1)))) == ()
        assert provider.get_trade("SYNTHETIC.TRADE.CU", context=before).trade_id == "SYNTHETIC.TRADE.CU"
        assert provider.get_clearing_record("SYN-OIL-CASH", context=before).clearing_house_id == "SYNTHETIC.CCP"
        assert provider.get_curve_assignment("SYN-OIL-CASH", context=before).forward_curve_id == (
            "SYNTHETIC.CURVE.BRENT")
        assert len(provider.get_delivery_schedule("SYN-OIL-APR27", context=before).entries) == 2
        flex = provider.get_forward("SYN-OIL-FLEX", context=before)
        assert provider.get_elections(flex, context=before).quantity == 9500
        assert provider.get_elections(flex, context=ForwardContext(as_of=at((2, 1)))) is None

    def test_provider_feeds_resolution_and_validation(self) -> None:
        provider = self.provider()
        context = ForwardContext(as_of=at((4, 20)), delivery_provider=provider, nomination_provider=provider)
        booked = adapt_record(example("outright", "forward_contract")).value
        result = resolve_forward(booked, context, ResolutionInputs(
            buyer=PartyReference(party_id="B"), seller=PartyReference(party_id="S")))
        assert result.delivery.actuals.delivered == 5000  # the synthetic delivery record
        confirmed = provider.get_confirmed_terms("SYN-OIL-APR27", context=context)
        assert validate_forward(booked, confirmed_terms=confirmed).is_valid
        amended = adapt_record(example("outright", "forward_amendment")).value.amended_terms
        report = validate_forward(booked, confirmed_terms=replace(amended, metadata=confirmed.metadata))
        assert report.of_kind(IssueKind.CONFLICTING_RECORD)
        with pytest.raises(Exception, match="knowledge time"):
            provider.get_forward("SYN-OIL-APR27", context=ForwardContext(as_of=at((1, 1))))


class TestChoiceChanges:
    def test_only_a_named_confirmer_verifies(self) -> None:
        payload = {**example("outright", "otc_confirmation"), "source_type": "external_provider",
                   "source_id": "CONFIRMATION.PLATFORM"}
        payload["data"] = {k: v for k, v in payload["data"].items() if k != "confirmed_by"}
        metadata = adapt_record(payload).value.instrument.metadata
        assert metadata.verification_status is VerificationStatus.EXTERNALLY_SUPPLIED
        assert metadata.verified_by is None

    def test_broker_and_booking_of_one_trade_agree(self) -> None:
        broker = example("metals", "broker_record")
        booking = {**broker, "record_type": "forward_trade", "source_id": "SYNTHETIC.DESK",
                   "data": {**broker["data"]["trade"], "execution_method": "bilateral"}}
        context = ForwardContext(as_of=at((4, 1)))
        provider = ForwardRecordProvider([broker, booking])
        assert provider.get_trade("SYNTHETIC.TRADE.CU", context=context).quantity == 25
        assert len(provider.trade_records("SYNTHETIC.TRADE.CU", context=context)) == 2
        changed = json.loads(json.dumps(booking))
        changed["data"]["contract"]["quantity"]["quantity"] = "30"
        with pytest.raises(Exception, match=r"quantity.*SYNTHETIC\.DESK"):
            ForwardRecordProvider([broker, changed]).get_trade("SYNTHETIC.TRADE.CU", context=context)
