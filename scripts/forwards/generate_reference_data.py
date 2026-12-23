"""Generate the forwards reference_data schemas and synthetic examples.

Usage (project venv)::

    python scripts/forwards/generate_reference_data.py [reference_data directory]

Without an argument it writes into the installed package's ``reference_data``
folder. Every example is synthetic and labelled so; check the output with
``pytest tests/instruments/forwards/test_reference_data_section.py``.
"""

import json
import sys
from pathlib import Path

from commodex.instruments.forwards.enums import (
    ClearingMethod,
    ForwardContractType,
    ForwardExecutionMethod,
    ForwardFlexibility,
    ForwardQuantityBasis,
    ForwardSettlementMethod,
)
from commodex.instruments.forwards.exposure.common import (
    CalculationStatus,
    ForwardExposureType,
)
from commodex.instruments.forwards.lifecycle.amendments import ForwardAmendmentKind
from commodex.instruments.forwards.settlement.collateral import (
    ClearingArrangementKind,
    CollateralSegregationKind,
)
from commodex.instruments.lifecycle.delivery.types import DeliveryLifecycleStatus
from commodex.instruments.lifecycle.nominations.types import (
    NominationKind,
    NominationStatus,
)

ROOT = (Path(sys.argv[1]) if len(sys.argv) > 1
        else Path(__import__("commodex.instruments.forwards", fromlist=["_"]).__file__).parent / "reference_data")
values = lambda enum: [m.value for m in enum]

TEXT = {"type": "string", "pattern": "\\S"}
DATE = {"type": "string", "format": "date"}
STAMP = {"type": "string", "format": "date-time"}
DECIMAL = {"type": "string", "pattern": "^-?[0-9]+(\\.[0-9]+)?$"}
UNSIGNED = {"type": "string", "pattern": "^[0-9]+(\\.[0-9]+)?$"}
CURRENCY = {"type": "string", "pattern": "^[A-Z]{3}$"}
QUOTE = {"type": "string", "pattern": "^[A-Z]{3}\\s*/\\s*\\S+$"}
REF = lambda name: {"$ref": f"#/$defs/{name}"}


def obj(required, properties, **extra):
    return {"type": "object", "additionalProperties": False, "required": list(required),
            "properties": properties, **extra}


DEFS = {
    "fixing": obj(["name", "observable_id", "observation_date"],
                  {"name": TEXT, "observable_id": TEXT, "observation_date": DATE}),
    "quantity": obj(["quantity", "unit"], {"quantity": UNSIGNED, "unit": TEXT,
                                          "basis": {"enum": values(ForwardQuantityBasis)}}),
    "pricing": obj(["method", "currency", "quotation_unit"], {
        "method": {"enum": ["fixed", "floating", "differential", "indexed", "average", "basis"]},
        "currency": CURRENCY, "quotation_unit": QUOTE, "price": DECIMAL, "differential": DECIMAL,
        "multiplier": DECIMAL, "fixing": REF("fixing"),
        "fixings": {"type": "array", "minItems": 1, "items": REF("fixing")},
        "weights": {"type": "array", "minItems": 1, "items": UNSIGNED},
        "receive": REF("fixing"), "pay": REF("fixing"),
    }, allOf=[
        {"if": {"properties": {"method": {"const": m}}}, "then": {"required": r}}
        for m, r in (("fixed", ["price"]), ("floating", ["fixing"]), ("differential", ["fixing", "differential"]),
                     ("indexed", ["fixing"]), ("average", ["fixings"]), ("basis", ["receive", "pay"]))
    ]),
    "delivery": obj([], {"start": DATE, "end": DATE, "location_id": TEXT, "grade_id": TEXT, "mechanism": TEXT,
                         "incoterm": TEXT}),
    "settlement": obj(["method"], {"method": {"enum": values(ForwardSettlementMethod)}, "currency": CURRENCY}),
    "flexibility": obj(["mode"], {"mode": {"enum": values(ForwardFlexibility)}, "rule_reference": TEXT}),
    "convention": obj([], {"agreement_id": TEXT, "agreement_type": TEXT,
                           "execution": {"enum": values(ForwardExecutionMethod)},
                           "clearing": {"enum": values(ClearingMethod)},
                           "effective_from": DATE, "effective_to": DATE}),
}
DEFINITION = {"commodity_id": TEXT, "specification_id": TEXT, "specification_version": TEXT, "trade_date": DATE,
              "effective_date": DATE, "maturity_date": DATE, "contract_id": TEXT, "product_id": TEXT,
              "quantity": REF("quantity"), "pricing": REF("pricing"), "settlement": REF("settlement"),
              "flexibility": REF("flexibility"), "convention": REF("convention")}
DEFS["contract"] = obj(
    ["instrument_id", "commodity_id", "specification_id", "trade_date", "direction", "quantity", "pricing",
     "settlement"],
    {"instrument_id": TEXT, "direction": {"enum": ["buy", "sell"]}, "delivery": REF("delivery"),
     "settlement_reference": REF("fixing"), **DEFINITION})


def trade(method_required):
    required = ["trade_id", "contract", "party", "counterparty"] + (["execution_method"] if method_required else [])
    return obj(required, {"trade_id": TEXT, "contract": REF("contract"), "party": TEXT, "counterparty": TEXT,
                          "execution_method": {"enum": values(ForwardExecutionMethod)}, "executed_at": STAMP,
                          "execution_price": DECIMAL, "quantity": UNSIGNED, "transaction_id": TEXT})


DATA = {
    "forward_product": obj(["product_id", "commodity_id", "specification_id"], {
        "product_id": TEXT, "commodity_id": TEXT, "specification_id": TEXT, "specification_version": TEXT,
        "contract_type": {"enum": values(ForwardContractType)}, "convention": REF("convention")}),
    "forward_contract": REF("contract"),
    "forward_trade": trade(True),
    "forward_leg": obj(["leg_id", "contract", "buyer", "seller"], {
        "leg_id": TEXT, "contract": REF("contract"), "buyer": TEXT, "seller": TEXT, "role": TEXT,
        "credit_reference": TEXT}),
    "forward_convention": REF("convention"),
    "forward_pricing": REF("pricing"),
    "forward_quantity": REF("quantity"),
    "forward_delivery": REF("delivery"),
    "forward_settlement": REF("settlement"),
    "forward_strip": obj(["strip_id", "periods", "commodity_id", "specification_id", "trade_date", "quantity",
                          "pricing", "settlement"], {
        "strip_id": TEXT, "periods": {"type": "array", "minItems": 1,
                                      "items": obj(["start", "end"], {"start": DATE, "end": DATE})},
        **{k: v for k, v in DEFINITION.items() if k not in ("effective_date", "maturity_date")}}),
    "forward_flexibility": REF("flexibility"),
    "forward_election": obj(["instrument_id", "decided_at"], {
        "instrument_id": TEXT, "decided_at": STAMP, "quantity": UNSIGNED, "delivery_date": DATE,
        "location_id": TEXT, "grade_id": TEXT}, minProperties=3),
    "forward_amendment": obj(["amendment_id", "kind", "reason", "effective_date", "recorded_at",
                              "amended_contract"], {
        "amendment_id": TEXT, "kind": {"enum": values(ForwardAmendmentKind)}, "reason": TEXT,
        "effective_date": DATE, "recorded_at": STAMP, "amended_contract": REF("contract"),
        "affected_periods": {"type": "array", "items": TEXT}, "affected_legs": {"type": "array", "items": TEXT}}),
    "forward_exposure": obj(["instrument_id", "exposure_type", "direction", "commodity_id", "calculation_status",
                             "physical"], {
        "instrument_id": TEXT, "leg_id": TEXT, "exposure_type": {"enum": values(ForwardExposureType)},
        "direction": {"enum": ["buy", "sell"]}, "commodity_id": TEXT,
        "calculation_status": {"enum": values(CalculationStatus)}, "physical": {"type": "boolean"},
        "quantity": obj(["quantity", "unit"], {"quantity": DECIMAL, "unit": TEXT}),
        "amount": obj(["amount", "currency"], {"amount": DECIMAL, "currency": CURRENCY}),
        "grade_id": TEXT, "location_id": TEXT, "pricing_reference": TEXT, "delivery_start": DATE,
        "delivery_end": DATE, "fixing_date": DATE, "quotation_currency": CURRENCY, "settlement_currency": CURRENCY,
        "notes": {"type": "array", "items": TEXT}}),
    "otc_confirmation": obj(["confirmation_id", "confirmed_at", "contract"], {
        "confirmation_id": TEXT, "confirmed_at": STAMP, "method": TEXT, "confirmed_by": TEXT,
        "document_reference": TEXT, "contract": REF("contract")}),
    "broker_record": obj(["broker_id", "broker_reference", "trade"], {
        "broker_id": TEXT, "broker_reference": TEXT, "trade": trade(False)}),
    "etrm_record": obj(["system", "record_id", "contract"], {
        "system": TEXT, "record_id": TEXT, "record_version": TEXT, "contract": REF("contract")}),
    "clearing_record": obj(["agreement_id", "arrangement", "party_a", "party_b", "instrument_ids"], {
        "agreement_id": TEXT, "arrangement": {"enum": values(ClearingArrangementKind)}, "party_a": TEXT,
        "party_b": TEXT, "instrument_ids": {"type": "array", "minItems": 1, "uniqueItems": True, "items": TEXT},
        "clearing_house_id": TEXT, "minimum_transfer_amount": UNSIGNED,
        "segregation": {"enum": values(CollateralSegregationKind)}}),
    "delivery_schedule": obj(["instrument_id", "unit", "deliveries"], {
        "instrument_id": TEXT, "unit": TEXT, "deliveries": {"type": "array", "minItems": 1, "items": obj(
            ["start", "end", "quantity"], {"start": DATE, "end": DATE, "quantity": UNSIGNED, "label": TEXT})}}),
    "delivery_record": obj(["delivery_id", "instrument_id", "quantity", "unit", "delivered_at", "location_id"], {
        "delivery_id": TEXT, "instrument_id": TEXT, "quantity": UNSIGNED, "unit": TEXT, "delivered_at": STAMP,
        "location_id": TEXT, "status": {"enum": values(DeliveryLifecycleStatus)}, "accepted_quantity": UNSIGNED,
        "rejected_quantity": UNSIGNED, "grade_id": TEXT, "document_references": {"type": "array", "items": TEXT}}),
    "nomination_record": obj(["nomination_id", "instrument_id", "status", "nominating_party_id",
                              "nominated_quantity", "unit", "submitted_at"], {
        "nomination_id": TEXT, "instrument_id": TEXT, "kind": {"enum": values(NominationKind)},
        "status": {"enum": values(NominationStatus)}, "nominating_party_id": TEXT, "nominated_quantity": UNSIGNED,
        "unit": TEXT, "submitted_at": STAMP, "confirmed_quantity": UNSIGNED, "scheduled_quantity": UNSIGNED,
        "counterparty_id": TEXT, "delivery_point": TEXT, "supersedes_nomination_id": TEXT, "reason": TEXT,
        "revision_number": {"type": "integer", "minimum": 1}}),
    "curve_assignment": obj(["commodity_id"], {
        "instrument_id": TEXT, "commodity_id": TEXT, "quotation_unit": QUOTE, "quotation_currency": CURRENCY,
        "delivery_start": DATE, "delivery_end": DATE, "location_id": TEXT, "grade_id": TEXT,
        "forward_curve_id": TEXT, "discount_curve_id": TEXT,
        "fx_curves": {"type": "object", "additionalProperties": TEXT,
                      "propertyNames": {"pattern": "^[A-Z]{3}/[A-Z]{3}$"}}},
        anyOf=[{"required": ["forward_curve_id"]}, {"required": ["discount_curve_id"]}, {"required": ["fx_curves"]}]),
}

TITLES = {k: k.replace("_", " ").capitalize() for k in DATA}

schemas = ROOT / "schemas"
schemas.mkdir(parents=True, exist_ok=True)
for kind, data in DATA.items():
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://commodex.dev/schemas/forwards/{kind}.schema.json",
        "title": f"Forwards {TITLES[kind].lower()} record",
        "description": "Version 1 external record. Values that are exact (prices, quantities) are strings.",
        **obj(["schema_version", "record_type", "source_type", "source_id", "recorded_at", "data"], {
            "schema_version": {"const": "1.0.0"}, "record_type": {"const": kind},
            "source_type": {"enum": ["synthetic", "user_defined", "external_provider"]},
            "source_id": TEXT, "recorded_at": STAMP, "data": data}),
        "allOf": [{"if": {"properties": {"source_type": {"const": "synthetic"}}},
                   "then": {"properties": {"source_id": {"pattern": "^SYNTHETIC\\."}}}}],
        "$defs": DEFS,
    }
    (schemas / f"{kind}.schema.json").write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")

# ------------------------------------------------------------------------------------------------ examples

FIX = lambda name, obs, day: {"name": name, "observable_id": obs, "observation_date": day}


def record(kind, folder, data, recorded="2027-01-04T09:00:00Z"):
    return folder, kind, {"schema_version": "1.0.0", "record_type": kind, "source_type": "synthetic",
                          "source_id": f"SYNTHETIC.FORWARDS.{folder.upper()}", "recorded_at": recorded, "data": data}


def contract(iid, commodity, quantity, unit, pricing, *, direction="buy", start="2027-04-01", end="2027-04-30",
             settlement="physical", currency="USD", **extra):
    out = {"instrument_id": iid, "commodity_id": commodity, "specification_id": f"SYNTHETIC.{commodity}.SPEC",
           "trade_date": "2027-01-04", "maturity_date": end, "direction": direction,
           "quantity": {"quantity": quantity, "unit": unit}, "pricing": pricing,
           "settlement": {"method": settlement, "currency": currency}}
    if settlement == "physical":
        out["delivery"] = {"start": start, "end": end, "location_id": f"SYNTHETIC.{commodity}.HUB"}
    out.update(extra)
    return out


FIXED_OIL = {"method": "fixed", "currency": "USD", "quotation_unit": "USD/bbl", "price": "75.50"}
OIL = contract("SYN-OIL-APR27", "CRUDE_OIL", "10000", "bbl", FIXED_OIL)
CASH_REF = FIX("SYN-BRENT-APR", "SYNTHETIC.BRENT.FRONT_MONTH", "2027-04-30")

EXAMPLES = [
    record("forward_contract", "outright", OIL),
    record("forward_product", "outright", {"product_id": "SYNTHETIC.CRUDE.FWD", "commodity_id": "CRUDE_OIL",
                                           "specification_id": "SYNTHETIC.CRUDE_OIL.SPEC",
                                           "specification_version": "1", "contract_type": "outright"}),
    record("forward_convention", "outright", {"agreement_id": "SYNTHETIC.MASTER.1", "agreement_type": "master",
                                              "execution": "bilateral", "clearing": "uncleared",
                                              "effective_from": "2026-01-01"}),
    record("otc_confirmation", "outright", {"confirmation_id": "SYNTHETIC.CONF.1",
                                            "confirmed_at": "2027-01-05T10:00:00Z", "method": "platform",
                                            "confirmed_by": "SYNTHETIC.CONFIRMATION.DESK", "contract": OIL},
           "2027-01-05T10:00:00Z"),
    record("forward_amendment", "outright", {
        "amendment_id": "SYNTHETIC.AMEND.1", "kind": "quantity", "reason": "Synthetic volume increase",
        "effective_date": "2027-02-01", "recorded_at": "2027-01-20T12:00:00Z", "affected_periods": ["2027-04"],
        "amended_contract": {**OIL, "quantity": {"quantity": "12000", "unit": "bbl"}}}, "2027-01-20T12:00:00Z"),
    record("forward_exposure", "outright", {
        "instrument_id": "SYN-OIL-APR27", "exposure_type": "delivery", "direction": "buy",
        "commodity_id": "CRUDE_OIL", "calculation_status": "determined", "physical": True,
        "quantity": {"quantity": "10000", "unit": "bbl"}, "delivery_start": "2027-04-01",
        "delivery_end": "2027-04-30", "location_id": "SYNTHETIC.CRUDE_OIL.HUB"}),
    record("forward_trade", "deliverable", {"trade_id": "SYNTHETIC.TRADE.1", "contract": OIL,
                                            "party": "SYNTHETIC.BUYER", "counterparty": "SYNTHETIC.SELLER",
                                            "execution_method": "bilateral",
                                            "executed_at": "2027-01-04T08:30:00Z", "execution_price": "75.50"}),
    record("forward_quantity", "deliverable", {"quantity": "10000", "unit": "bbl", "basis": "fixed"}),
    record("forward_delivery", "deliverable", {"start": "2027-04-01", "end": "2027-04-30",
                                               "location_id": "SYNTHETIC.CRUDE_OIL.HUB", "incoterm": "FOB"}),
    record("delivery_schedule", "deliverable", {"instrument_id": "SYN-OIL-APR27", "unit": "bbl", "deliveries": [
        {"start": "2027-04-01", "end": "2027-04-15", "quantity": "5000", "label": "first half"},
        {"start": "2027-04-16", "end": "2027-04-30", "quantity": "5000", "label": "second half"}]}),
    record("nomination_record", "deliverable", {
        "nomination_id": "SYNTHETIC.NOM.1", "instrument_id": "SYN-OIL-APR27", "kind": "initial",
        "status": "confirmed", "nominating_party_id": "SYNTHETIC.BUYER", "nominated_quantity": "5000",
        "confirmed_quantity": "5000", "unit": "bbl", "submitted_at": "2027-03-20T09:00:00Z"},
           "2027-03-20T09:00:00Z"),
    record("delivery_record", "deliverable", {
        "delivery_id": "SYNTHETIC.DEL.1", "instrument_id": "SYN-OIL-APR27", "quantity": "5000", "unit": "bbl",
        "delivered_at": "2027-04-10T16:00:00Z", "location_id": "SYNTHETIC.CRUDE_OIL.HUB", "status": "completed"},
           "2027-04-10T16:00:00Z"),
    record("forward_contract", "cash_settled", contract(
        "SYN-OIL-CASH", "CRUDE_OIL", "5000", "bbl", FIXED_OIL, settlement="cash", settlement_reference=CASH_REF)),
    record("forward_settlement", "cash_settled", {"method": "cash", "currency": "USD"}),
    record("clearing_record", "cash_settled", {
        "agreement_id": "SYNTHETIC.CCP.ACCOUNT", "arrangement": "centrally_cleared", "party_a": "SYNTHETIC.BUYER",
        "party_b": "SYNTHETIC.CCP", "instrument_ids": ["SYN-OIL-CASH"], "clearing_house_id": "SYNTHETIC.CCP"}),
    record("curve_assignment", "cash_settled", {
        "instrument_id": "SYN-OIL-CASH", "commodity_id": "CRUDE_OIL", "quotation_unit": "USD/bbl",
        "quotation_currency": "USD", "delivery_start": "2027-04-01", "delivery_end": "2027-04-30",
        "forward_curve_id": "SYNTHETIC.CURVE.BRENT", "discount_curve_id": "SYNTHETIC.CURVE.USD_OIS"}),
    record("forward_contract", "average_price", contract(
        "SYN-OIL-AVG", "CRUDE_OIL", "3000", "bbl", {
            "method": "average", "currency": "USD", "quotation_unit": "USD/bbl",
            "fixings": [FIX(f"SYN-D{d}", "SYNTHETIC.BRENT.DATED", f"2027-04-{d:02d}") for d in (12, 13, 14)]})),
    record("forward_pricing", "average_price", {
        "method": "average", "currency": "USD", "quotation_unit": "USD/bbl", "weights": ["1", "2"],
        "fixings": [FIX("SYN-W1", "SYNTHETIC.BRENT.DATED", "2027-04-12"),
                    FIX("SYN-W2", "SYNTHETIC.BRENT.DATED", "2027-04-13")]}),
    record("forward_contract", "basis", contract(
        "SYN-OIL-DIFF", "CRUDE_OIL", "10000", "bbl", {
            "method": "differential", "currency": "USD", "quotation_unit": "USD/bbl", "differential": "-1.25",
            "fixing": FIX("SYN-BRENT-MAR", "SYNTHETIC.BRENT.FRONT_MONTH", "2027-03-31")})),
    record("forward_pricing", "basis", {
        "method": "basis", "currency": "USD", "quotation_unit": "USD/bbl",
        "receive": FIX("SYN-HUB-A", "SYNTHETIC.HUB_A", "2027-04-30"),
        "pay": FIX("SYN-HUB-B", "SYNTHETIC.HUB_B", "2027-04-30")}),
    record("forward_strip", "strips", {
        "strip_id": "SYN-GAS-Q2", "commodity_id": "NATURAL_GAS", "specification_id": "SYNTHETIC.NATURAL_GAS.SPEC",
        "trade_date": "2027-01-04", "quantity": {"quantity": "31000", "unit": "MWh"},
        "pricing": {"method": "fixed", "currency": "EUR", "quotation_unit": "EUR/MWh", "price": "32.10"},
        "settlement": {"method": "physical", "currency": "EUR"},
        "periods": [{"start": "2027-04-01", "end": "2027-04-30"}, {"start": "2027-05-01", "end": "2027-05-31"},
                    {"start": "2027-06-01", "end": "2027-06-30"}]}),
    record("forward_flexibility", "flexible", {"mode": "elective", "rule_reference": "SYNTHETIC.RULE.VOLUME"}),
    record("forward_contract", "flexible", {**OIL, "instrument_id": "SYN-OIL-FLEX",
                                            "flexibility": {"mode": "elective",
                                                            "rule_reference": "SYNTHETIC.RULE.VOLUME"}}),
    record("forward_election", "flexible", {"instrument_id": "SYN-OIL-FLEX", "decided_at": "2027-03-01T09:00:00Z",
                                            "quantity": "9500"}, "2027-03-01T09:00:00Z"),
    record("forward_contract", "energy", contract(
        "SYN-GAS-MAY27", "NATURAL_GAS", "31000", "MWh",
        {"method": "fixed", "currency": "EUR", "quotation_unit": "EUR/MWh", "price": "31.40"},
        start="2027-05-01", end="2027-05-31", currency="EUR")),
    record("etrm_record", "energy", {"system": "SYNTHETIC.ETRM", "record_id": "DEAL-0001", "record_version": "3",
                                     "contract": contract(
        "SYN-POWER-Q3", "ELECTRICITY", "22080", "MWh",
        {"method": "fixed", "currency": "EUR", "quotation_unit": "EUR/MWh", "price": "68.00"},
        start="2027-07-01", end="2027-09-30", currency="EUR")}),
    record("broker_record", "metals", {"broker_id": "SYNTHETIC.BROKER", "broker_reference": "SYN-BRK-42", "trade": {
        "trade_id": "SYNTHETIC.TRADE.CU", "party": "SYNTHETIC.FABRICATOR", "counterparty": "SYNTHETIC.MINER",
        "executed_at": "2027-01-04T11:00:00Z", "contract": contract(
            "SYN-CU-JUN27", "COPPER", "25", "t",
            {"method": "fixed", "currency": "USD", "quotation_unit": "USD/t", "price": "9400"},
            start="2027-06-01", end="2027-06-30")}}),
    record("forward_contract", "agriculture", contract(
        "SYN-WHEAT-SEP27", "WHEAT", "5000", "t",
        {"method": "differential", "currency": "USD", "quotation_unit": "USD/t", "differential": "12.50",
         "fixing": FIX("SYN-WHEAT-REF", "SYNTHETIC.WHEAT.SEP_FUTURE", "2027-08-31")},
        start="2027-09-01", end="2027-09-30")),
    record("forward_leg", "industrial", {"leg_id": "PURCHASE", "buyer": "SYNTHETIC.PLANT",
                                         "seller": "SYNTHETIC.SUPPLIER", "role": "purchase",
                                         "contract": contract(
        "SYN-UREA-Q2", "UREA", "2000", "t",
        {"method": "fixed", "currency": "USD", "quotation_unit": "USD/t", "price": "345"},
        start="2027-04-01", end="2027-06-30")}),
    record("forward_contract", "environmental", contract(
        "SYN-EUA-DEC27", "EU_ALLOWANCE", "50000", "tCO2e",
        {"method": "fixed", "currency": "EUR", "quotation_unit": "EUR/tCO2e", "price": "88.20"},
        settlement="registry", currency="EUR", maturity_date="2027-12-15")),
    record("forward_contract", "freight", contract(
        "SYN-FFA-C5-APR27", "FREIGHT-C5", "30000", "t",
        {"method": "fixed", "currency": "USD", "quotation_unit": "USD/t", "price": "9.75"},
        settlement="cash", settlement_reference=FIX("SYN-C5-APR", "SYNTHETIC.ROUTE.C5", "2027-04-30"))),
]

examples = ROOT / "examples"
for folder, kind, payload in EXAMPLES:
    target = examples / folder
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{kind}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
print(len(DATA), "schemas,", len(EXAMPLES), "examples")
