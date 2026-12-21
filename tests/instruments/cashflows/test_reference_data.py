"""Each synthetic example exercises a different customer input."""

import json
from importlib.resources import files

import pytest

from commodex.instruments.cashflows.adapters import get_schema, load_record, parse_record
from commodex.instruments.cashflows.exceptions import CashFlowValidationError
from commodex.instruments.cashflows.serialisation import serialise_cashflow

jsonschema = pytest.importorskip("jsonschema")
ROOT = files("commodex.instruments.cashflows").joinpath("reference_data", "examples")


@pytest.mark.parametrize("example,kind,expected", [
    ("fixed_price_delivery", "cashflow", "CashFlow"),
    ("provisional_pricing", "payment_conventions", "PaymentDateRule"),
    ("commodity_swap", "netting_agreement", "NettingAgreementRule"),
    ("futures_settlement", "fee_schedule", "VenueFeeSchedule"),
    ("option_premium", "payment_record", "PaymentRecord"),
    ("storage_agreement", "payment_schedule", "CashFlowSchedule"),
    ("freight_invoice", "invoice", "Invoice"),
    ("multi_currency_payment", "fx_fixing", "FXFixing"),
    ("commodity_financing", "collateral_transfer", "CollateralTransferSpec"),
])
def test_example(example, kind, expected):
    raw = ROOT.joinpath(example + ".json").read_bytes()
    data = json.loads(raw)
    source = data["metadata"]["attributes"] if kind == "cashflow" else data
    assert source["source_type"] == "synthetic"
    jsonschema.Draft202012Validator.check_schema(get_schema(kind))
    record = load_record(kind, raw)
    assert type(record).__name__ == expected
    assert parse_record(kind, data) == record
    assert data == json.loads(raw)
    if kind == "cashflow":
        assert parse_record(kind, serialise_cashflow(record)) == record
    with pytest.raises(CashFlowValidationError):
        parse_record(kind, dict(data, schema_version="99"))


@pytest.mark.parametrize("changes", [{"rate": "0"}, {"rate": 1.1}, {"quote": "EUR"}, {"timestamp": "tomorrow"}])
def test_invalid_fixing(changes):
    raw = ROOT.joinpath("multi_currency_payment.json").read_bytes()
    with pytest.raises(CashFlowValidationError) as error:
        parse_record("fx_fixing", dict(json.loads(raw), **changes))
    assert error.value.__cause__ is not None


def test_only_packaged_schemas():
    with pytest.raises(CashFlowValidationError):
        get_schema("../examples/commodity_swap")


def test_duplicate_monetary_field():
    raw = ROOT.joinpath("option_premium.json").read_text(encoding="utf-8")
    with pytest.raises(CashFlowValidationError, match="Invalid reference record JSON"):
        load_record("payment_record", raw.replace('"amount":', '"amount": "0", "amount":'))


def test_payment_precision():
    data = json.loads(ROOT.joinpath("option_premium.json").read_bytes())
    data["amount"] = "1250.00000000000000012300"
    assert str(parse_record("payment_record", data).amount) == data["amount"]
