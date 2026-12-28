"""Generate the swaps reference_data schemas and synthetic examples.

Usage (project venv)::

    python scripts/swaps/generate_reference_data.py [reference_data directory]

Without an argument it writes into the installed package's ``reference_data``
folder. The schemas are derived from the record classes themselves
(:func:`commodex.instruments.base.support.records.record_schema`), so the
record format cannot drift from the code. Every example is synthetic and
labelled so: its ``source_type`` is ``synthetic``, its ``source_id`` starts
``SYNTHETIC.`` and every identifier it defines starts ``SYNTHETIC`` or
``SYN-``. None of the figures are real prices, terms or collateral balances.
Every example is adapted after writing, so a broken example fails here.
"""

import json
import sys
from pathlib import Path

from commodex.instruments.base.support.physical import PhysicalFactor
from commodex.instruments.base.support.records import record_schema
from commodex.instruments.base.types import PartyReference
from commodex.instruments.swaps.adapters.records import RECORD_CLASSES, adapt_record
from commodex.instruments.swaps.legs.fixed import FixedPriceSchedule
from commodex.instruments.swaps.legs.formula import FormulaDefinition
from commodex.instruments.swaps.registry import SECTORS

ROOT = (Path(sys.argv[1]) if len(sys.argv) > 1
        else Path(__import__("commodex.instruments.swaps", fromlist=["_"]).__file__).parent / "reference_data")
TEXT = {"type": "string", "pattern": "\\S"}
STAMP = {"type": "string", "format": "date-time"}


def schema_for(kind: str, cls) -> dict:
    defs: dict = {}
    special = {PartyReference: {"anyOf": [TEXT, {"$ref": "#/$defs/PartyReference"}]}}
    record_schema(PartyReference, defs)
    data = record_schema(cls, defs, special=special)
    rule = defs.get("LegPriceRule")
    if rule is not None:  # fields typed loosely in code, read as records by the adapter
        rule["properties"]["fixed_schedule"] = {"anyOf": [record_schema(FixedPriceSchedule, defs, special=special),
                                                          {"type": "null"}]}
        rule["properties"]["conversion_factors"] = {"type": "array",
                                                    "items": record_schema(PhysicalFactor, defs, special=special)}
        rule["properties"]["formula"] = {"anyOf": [record_schema(FormulaDefinition, defs, special=special),
                                                   {"type": "null"}]}
    if kind == "swap":
        data = {"type": "object", "additionalProperties": False, "required": ["swap"],
                "properties": {"swap": data, "sector": {"enum": sorted(SECTORS)}, "sector_terms": {"type": "object"}}}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://commodex.dev/schemas/swaps/{kind}.schema.json",
        "title": f"Swap {kind.replace('_', ' ')} record",
        "description": f"Version 1 external record, derived from {cls.__module__}.{cls.__qualname__}. "
                       "Exact values (prices, quantities, amounts) are strings.",
        "type": "object", "additionalProperties": False,
        "required": ["schema_version", "record_type", "source_type", "source_id", "recorded_at", "data"],
        "properties": {"schema_version": {"const": "1.0.0"}, "record_type": {"const": kind},
                       "source_type": {"enum": ["synthetic", "user_defined", "external_provider"]},
                       "source_id": TEXT, "recorded_at": STAMP, "data": data},
        "allOf": [{"if": {"properties": {"source_type": {"const": "synthetic"}}},
                   "then": {"properties": {"source_id": {"pattern": "^SYNTHETIC\\."}}}}],
        "$defs": defs,
    }


schemas = ROOT / "schemas"
schemas.mkdir(parents=True, exist_ok=True)
for kind, cls in RECORD_CLASSES.items():
    (schemas / f"{kind}.schema.json").write_text(json.dumps(schema_for(kind, cls), indent=2) + "\n",
                                                 encoding="utf-8")

# ------------------------------------------------------------------------------------------------ examples

MONTHLY = {"frequency": "monthly", "payment_lag": {"offset": 5}}


def benchmark(bid, currency="USD", unit="bbl"):
    return {"benchmark_id": bid, "currency": currency, "unit": unit}


def leg(leg_id, payer, receiver, price_rule, quantity, unit, *, currency="USD", schedule=MONTHLY,
        commodity="SYNTHETIC.CRUDE"):
    return {"leg_id": leg_id, "payer": payer, "receiver": receiver, "commodity": {"commodity_id": commodity},
            "price_rule": price_rule, "quantity_rule": {"kind": "constant", "unit": unit, "quantity": quantity},
            "schedule": schedule, "payment_currency": currency, "rounding": {}}


def fixed(price, currency="USD", unit="bbl"):
    return {"kind": "fixed", "price_currency": currency, "price_unit": f"{currency}/{unit}", "fixed_price": price}


def floating(bid, currency="USD", unit="bbl", averaging="arithmetic_mean"):
    rule = {"kind": "floating", "price_currency": currency, "price_unit": f"{currency}/{unit}",
            "benchmarks": [benchmark(bid, currency, unit)]}
    return {**rule, "averaging": averaging} if averaging else rule  # no averaging: one published price


def swap(sid, bid, price, quantity, unit, *, currency="USD", commodity="SYNTHETIC.CRUDE", schedule=MONTHLY,
         start="2027-01-01", end="2027-03-31", averaging="arithmetic_mean", **extra):
    return {"instrument_id": sid, "specification": {"specification_id": "SYNTHETIC.SWAP"},
            "trade_date": "2026-12-01", "effective_date": start, "termination_date": end,
            "legs": [leg("FIXED", "fixed_payer", "floating_payer", fixed(price, currency, unit), quantity, unit,
                         currency=currency, schedule=schedule, commodity=commodity),
                     leg("FLOATING", "floating_payer", "fixed_payer", floating(bid, currency, unit, averaging), quantity, unit,
                         currency=currency, schedule=schedule, commodity=commodity)],
            "settlement_terms": {}, "conventions": {}, **extra}


def record(kind, folder, data, recorded="2026-12-01T18:00:00Z"):
    return folder, kind, {"schema_version": "1.0.0", "record_type": kind, "source_type": "synthetic",
                          "source_id": f"SYNTHETIC.SWAPS.{folder.upper().replace('/', '.')}",
                          "recorded_at": recorded, "data": data}


CRUDE = swap("SYN-SWP-CRUDE-Q1", "SYNTHETIC.DATED", "70", "10000", "bbl")
GAS_MONTHLY = {**MONTHLY, "day_boundary": {"name": "gas_day", "timezone": "America/Chicago", "start": "09:00"}}
POWER_DAY = {"frequency": "daily", "payment_lag": {"offset": 2},
             "day_boundary": {"name": "power_day", "timezone": "UTC", "start": "00:00"}}
SECTOR_SWAPS = {
    "oil_and_products": ("oil.crude", CRUDE, {"price_source": "assessment"}),
    "gas_and_lng": ("gas.fixed_floating", swap("SYN-SWP-GAS", "SYNTHETIC.HUB.INDEX", "3.10", "150000", "MMBtu",
                                               commodity="SYNTHETIC.GAS", schedule=GAS_MONTHLY), {"method": "daily_average"}),
    "power": ("power.base", swap("SYN-SWP-PWR", "SYNTHETIC.POWER.DA", "60", "1", "MWh", currency="EUR",
                                 commodity="SYNTHETIC.POWER", schedule=POWER_DAY, start="2027-01-04",
                                 end="2027-01-04"), {}),
    "metals": ("metals.base", swap("SYN-SWP-CU", "SYNTHETIC.COPPER.OFFICIAL", "9000", "25", "t",
                                   commodity="SYNTHETIC.COPPER"),
               {"price_side": "offer", "official_price": "SYNTHETIC.COPPER.OFFICIAL"}),
    "agriculture": ("agriculture.grains", swap("SYN-SWP-CORN", "SYNTHETIC.CORN.NEARBY", "4.50", "50000", "bu",
                                               commodity="SYNTHETIC.CORN"), {"crop_year_start_month": 9}),
    "environmental": ("environmental.carbon", swap("SYN-SWP-EUA", "SYNTHETIC.ALLOWANCE.INDEX", "80", "10000", "t",
                                                   currency="EUR", commodity="SYNTHETIC.ALLOWANCE"),
                      {"scheme": "SYNTHETIC.ETS", "delivery_year": 2027}),
    "freight": ("freight", swap("SYN-SWP-C5", "SYNTHETIC.ROUTE.C5", "9.50", "50000", "t",
                                commodity="SYNTHETIC.ROUTE.C5"), {"route": "SYNTHETIC.ROUTE.C5", "basis": "tonnes"}),
    "industrial": ("industrial", swap("SYN-SWP-PE", "SYNTHETIC.POLYETHYLENE.MONTHLY", "1200", "500", "t",
                                      commodity="SYNTHETIC.POLYETHYLENE", averaging=None),
                   {"product": "SYNTHETIC.POLYETHYLENE", "publication": "monthly"}),
}

TRADE = {"trade_id": "SYN-T-1", "instrument": CRUDE, "executed_at": "2026-12-01T15:00:00Z",
         "parties": {"fixed_payer": "SYNTHETIC.BANK", "floating_payer": "SYNTHETIC.PRODUCER"}}
EXTENDIBLE = {**swap("SYN-SWP-EXT", "SYNTHETIC.DATED", "70", "10000", "bbl"),
              "features": [{"feature_id": "SYN-EXT", "kind": "extendible", "holder": "fixed_payer",
                            "terms": {"extension_date": "2027-06-30", "notice_days": 10,
                                      "notice_timezone": "Europe/London", "extension_basis": "same_terms",
                                      "extended_termination": "2027-12-31"}}]}
# An oil-linked gas price, 6-1-3: 0.50 + 0.14 x the six-month Brent average lagged one month, held for a quarter.
OIL_LINKED = {"kind": "formula", "price_currency": "USD", "price_unit": "USD/MMBtu", "formula": {
    "formula_id": "SYNTHETIC.OIL.LINKED", "constant": "0.50", "description": "SYNTHETIC 6-1-3 oil indexation",
    "components": [{"benchmark": benchmark("SYNTHETIC.BRENT"), "weight": "0.14", "lag_months": 1,
                    "window_months": 6, "hold_months": 3, "hold_anchor_month": 1, "averaging": "arithmetic_mean",
                    "floor": "40", "cap": "120"}]}}
FORMULA_SWAP = {**swap("SYN-SWP-OIL-LINKED", "SYNTHETIC.BRENT", "11", "100000", "MMBtu", commodity="SYNTHETIC.GAS",
                       start="2027-04-01", end="2027-06-30")}
FORMULA_SWAP["legs"] = [FORMULA_SWAP["legs"][0], {**FORMULA_SWAP["legs"][1], "leg_id": "FORMULA",
                                                   "price_rule": OIL_LINKED}]
EXAMPLES = [record("swap", f"sectors/{name}", {"swap": data, "sector": sector, "sector_terms": terms})
            for name, (sector, data, terms) in SECTOR_SWAPS.items()]
EXAMPLES.append(record("swap", "formulas", {"swap": FORMULA_SWAP}))
EXAMPLES += [
    record("swap_product", "records", {"product_id": "SYN-PRD-CRUDE", "specification":
                                       {"specification_id": "SYNTHETIC.SWAP"},
                                       "leg_templates": [{"leg_id": "FIXED", "kind": "fixed", "frequency": "monthly",
                                                          "payment_currency": "USD"},
                                                         {"leg_id": "FLOATING", "kind": "floating",
                                                          "frequency": "monthly",
                                                          "benchmark_ids": ["SYNTHETIC.DATED"],
                                                          "payment_currency": "USD"}],
                                       "description": "SYNTHETIC monthly crude fixed-floating swap"}),
    record("swap", "records", {"swap": EXTENDIBLE}),
    record("swap_leg", "records", CRUDE["legs"][1]),
    record("swap_schedule", "records", MONTHLY),
    record("swap_trade", "records", TRADE),
    record("fixing", "records", {"benchmark_id": "SYNTHETIC.DATED", "day": "2027-01-04", "value": "78.00",
                                 "published_at": "2027-01-04T17:30:00Z", "received_at": "2027-01-04T17:31:00Z",
                                 "source": "SYNTHETIC.ADMINISTRATOR"}, recorded="2027-01-04T17:31:00Z"),
    record("election", "records", {"feature_id": "SYN-EXT", "decided_by": "fixed_payer",
                                   "made_at": "2027-06-15T12:00:00Z", "decision": "extend"},
           recorded="2027-06-15T12:00:00Z"),
    record("amendment", "records", {"amendment_id": "SYN-AM-1", "amendment_type": "volume",
                                    "effective_date": "2027-03-01", "recorded_at": "2027-02-20T10:00:00Z",
                                    "quantity": "12000"}, recorded="2027-02-20T10:00:00Z"),
    record("novation", "records", {"novation_id": "SYN-NOV-1", "role": "fixed_payer",
                                   "incoming": {"party_id": "SYNTHETIC.BANK.TWO"}, "effective_date": "2027-03-01",
                                   "recorded_at": "2027-02-25T10:00:00Z",
                                   "consent_references": ["SYNTHETIC.CONSENT.1"]},
           recorded="2027-02-25T10:00:00Z"),
    record("termination", "records", {"amendment_id": "SYN-TERM-1", "termination_type": "partial",
                                      "effective_date": "2027-03-01", "recorded_at": "2027-02-25T10:00:00Z",
                                      "fraction": "0.5",
                                      "termination_amount": {"payer": "fixed_payer", "receiver": "floating_payer",
                                                             "amount": "25000", "currency": "USD",
                                                             "payment_date": "2027-03-03",
                                                             "source": "SYNTHETIC agreed amount"}},
           recorded="2027-02-25T10:00:00Z"),
    record("clearing_record", "records", {"clearing_id": "SYN-CLR-1",
                                          "clearing_house": {"party_id": "SYNTHETIC.CCP"},
                                          "effective_date": "2026-12-02", "recorded_at": "2026-12-01T20:00:00Z"},
           recorded="2026-12-01T20:00:00Z"),
    record("collateral_record", "records", {"record_id": "SYN-COL-1", "kind": "exposure", "amount": "250000",
                                            "currency": "USD", "as_of": "2027-02-15",
                                            "received_at": "2027-02-15T22:00:00Z",
                                            "source": "SYNTHETIC.COLLATERAL.AGENT", "held_by": "fixed_payer",
                                            "agreement_id": "SYNTHETIC.CSA.1"}, recorded="2027-02-15T22:00:00Z"),
    record("netting_group", "records", {"statement_id": "SYN-NET-1", "instrument_id": "SYN-SWP-CRUDE-Q1",
                                        "payment_date": "2027-02-05", "currency": "USD",
                                        "parties": ["fixed_payer", "floating_payer"], "payer": "floating_payer",
                                        "receiver": "fixed_payer", "net_amount": "80000.00",
                                        "received_at": "2027-02-04T09:00:00Z", "source": "SYNTHETIC.PLATFORM",
                                        "lines": [{"leg_id": "FIXED", "period_id": "FIXED:000",
                                                   "amount": "-700000.00"},
                                                  {"leg_id": "FLOATING", "period_id": "FLOATING:000",
                                                   "amount": "780000.00"}]}, recorded="2027-02-04T09:00:00Z"),
]

examples = ROOT / "examples"
for folder, kind, payload in EXAMPLES:
    target = examples / folder
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{kind}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    adapt_record(payload)  # every example must adapt
print(len(RECORD_CLASSES), "schemas,", len(EXAMPLES), "examples")
