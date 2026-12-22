"""Contract checks for the packaged synthetic records, with no external services."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.resources import files
from types import SimpleNamespace

import pytest

from commodex.instruments.observables.types import ObservationContext
from commodex.instruments.spot import MissingSpotInputError, PayableQuantityRule, SpotContext, SpotValidationError
from commodex.instruments.spot.adapters import RECORD_TYPES, SpotRecordProvider, adapt_record, get_schema, load_record

schema = pytest.importorskip("jsonschema")
EXAMPLES = files("commodex.instruments.spot").joinpath("reference_data", "examples")
NOW = datetime(2027, 1, 10, 14, tzinfo=UTC)
CTX = SpotContext(as_of=NOW)
EARLIER = replace(CTX, as_of=NOW - timedelta(minutes=1))


def example(group, kind):
    return json.loads(EXAMPLES.joinpath(group, kind + ".json").read_text(encoding="utf-8"))


def test_packaged_schemas_and_examples():
    kinds = set()
    for kind in RECORD_TYPES:
        schema.Draft202012Validator.check_schema(get_schema(kind))
    for group in ("energy", "metals", "agriculture", "industrial", "environmental", "services"):
        paths = [p for p in EXAMPLES.joinpath(group).iterdir() if p.name.endswith(".json")]
        assert paths
        for path in paths:
            record = load_record(path.read_bytes())
            assert record.source_type == "synthetic" and record.source_id.startswith("DEMO.")
            assert record.value is not None
            kinds.add(record.record_type)
    assert len(kinds) == 12 and kinds == set(RECORD_TYPES)


def test_cargo_provider_evidence():
    contract = adapt_record(example("energy", "spot_contract")).value
    instrument = contract.instrument
    provider = SpotRecordProvider(example("energy", name) for name in (
        "spot_convention", "measurement_record", "inspection_record", "delivery_record"))
    context = replace(CTX, convention_provider=provider, delivery_provider=provider,
                      inspection_provider=provider, measurement_provider=provider)
    rule = PayableQuantityRule(source_stage="payable", rule_reference="GAUGE", unit="bbl")
    early = replace(context, as_of=EARLIER.as_of)
    assert not contract.resolve(early, payable_rule=rule, strict=True).cashflows
    historical = replace(context, observation_context=ObservationContext(as_of=EARLIER.as_of.value))
    assert not contract.resolve(historical, payable_rule=rule, strict=True).cashflows
    assert not provider.get_delivery_records(instrument, context=early)
    assert not provider.get_inspections(instrument, context=early)
    convention, = provider.get_conventions(instrument, context=context)
    assert convention.contract_id == instrument.contract_id
    result = contract.resolve(context, payable_rule=rule, strict=True)
    assert result.cashflows[0].amount.value == Decimal("74887.50")
    delivery, = provider.get_delivery_records(instrument, context=context)
    evidence, = provider.get_inspections(instrument, context=context)
    assert delivery.delivery_id == evidence.inspection.delivery_id
    assert delivery.quantity == result.quantities.payable.value
    assert not provider.get_measurements(replace(instrument, instrument_id="OTHER"), context=context)


def test_execution_and_award_providers():
    trade = example("metals", "spot_trade")
    provider = SpotRecordProvider([trade, example("industrial", "spot_trade"),
                                   example("agriculture", "auction_result")])
    context = replace(CTX, trade_provider=provider, auction_provider=provider)
    with pytest.raises(MissingSpotInputError):
        provider.get_trade("T1", context=EARLIER)
    with pytest.raises(SpotValidationError, match="Ambiguous"):
        SpotRecordProvider([trade, trade]).get_trade("T1", context=context)
    exchange = context.trade_provider.get_trade("T1", context=context)
    assert exchange.execution_method == "exchange" and exchange.execution_price == 8000
    assert exchange.metadata.external_references["venue"] == "DEMO.VENUE"
    broker = context.trade_provider.get_trade("T2", context=context)
    assert broker.direction == "sell" and broker.execution_method == "voice_broker"
    assert broker.metadata.external_references["broker"] == "DEMO.BROKER"
    assert provider.get_auction_result("A1", context=EARLIER) is None
    awards = context.auction_provider.get_auction_result("A1", context=context)
    assert awards.lots[0].remaining_quantity == 100
    sale, = awards.to_trades()
    assert sale.quantity == 500 and sale.execution_price == Decimal(".30")


def test_registry_transfer_provider():
    provider = SpotRecordProvider([example("environmental", "registry_transfer")])
    context = replace(CTX, registry_provider=provider)
    asset = SimpleNamespace(instrument_id="GREEN")
    assert not provider.get_registry_transfers(asset, context=EARLIER)
    transfer, = context.registry_provider.get_registry_transfers(asset, context=context)
    assert transfer.registry_reference == "DEMO.REG" and transfer.transferred_quantity == 100


def test_invalid_records_fail_closed():
    data = example("industrial", "pricing_terms")
    for bad in (dict(data, schema_version="9"), dict(data, record_type="../spot_trade"),
                dict(data, recorded_at="2027-01-10"), dict(data, unexpected=True),
                dict(data, data=dict(data["data"], fixed_price=0.1))):
        with pytest.raises(SpotValidationError):
            adapt_record(bad)
    with pytest.raises(SpotValidationError, match="Duplicate"):
        load_record('{"data": {}, "data": {}}')
    with pytest.raises(SpotValidationError):
        get_schema("../spot_trade")
    data["data"]["fixed_price"] = "-0.0012300"
    assert adapt_record(data).value.fixed_price.as_tuple() == Decimal("-0.0012300").as_tuple()
