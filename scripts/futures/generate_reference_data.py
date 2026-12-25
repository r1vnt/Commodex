"""Generate the futures reference_data schemas and synthetic examples.

Usage (project venv)::

    python scripts/futures/generate_reference_data.py [reference_data directory]

Without an argument it writes into the installed package's ``reference_data``
folder. Every example is synthetic and labelled so: its ``source_type`` is
``synthetic``, its ``source_id`` starts ``SYNTHETIC.`` and every identifier
it defines starts ``SYNTHETIC`` or ``SYN-``. None of the figures are real
exchange terms, prices, margin rates or limits.
"""

import json
import sys
from pathlib import Path

from commodex.core.calendar.rolling.enums import (
    ContractSelectionType,
    RollExposureBasis,
)
from commodex.instruments.futures.continuous.definition import (
    AdjustmentDirection,
    AdjustmentMethod,
    PriceField,
    RollDateConvention,
    RollWeighting,
)
from commodex.instruments.futures.enums import (
    AssignmentMethod,
    DeliveryStyle,
    DifferentialBasis,
    FinalPriceSource,
    FinalSettlementStyle,
    MaturityType,
    TradeSide,
)
from commodex.instruments.futures.expiry.cascading import CascadeUnit
from commodex.instruments.futures.margin.account import MarginEntryKind
from commodex.instruments.futures.margin.requirements import MarginScope
from commodex.instruments.futures.registry import SECTORS
from commodex.instruments.futures.settlement.prices import SettlementPriceKind

ROOT = (Path(sys.argv[1]) if len(sys.argv) > 1
        else Path(__import__("commodex.instruments.futures", fromlist=["_"]).__file__).parent / "reference_data")
values = lambda enum: [m.value for m in enum]

TEXT = {"type": "string", "pattern": "\\S"}
DATE = {"type": "string", "format": "date"}
STAMP = {"type": "string", "format": "date-time"}
DECIMAL = {"type": "string", "pattern": "^-?[0-9]+(\\.[0-9]+)?$"}
UNSIGNED = {"type": "string", "pattern": "^[0-9]+(\\.[0-9]+)?$"}
CURRENCY = {"type": "string", "pattern": "^[A-Za-z]{3}$"}
COUNT = {"type": "integer", "minimum": 1}
REF = lambda name: {"$ref": f"#/$defs/{name}"}


def obj(required, properties, **extra):
    return {"type": "object", "additionalProperties": False, "required": list(required),
            "properties": properties, **extra}


EVENT_DATES = {"anyOf": [DATE, {"type": "array", "minItems": 1, "items": DATE}]}
DEFS = {
    "economics": obj(["contract_size", "size_unit", "currency", "quotation_unit", "tick_size"], {
        "contract_size": UNSIGNED, "size_unit": TEXT, "currency": CURRENCY, "quotation_unit": TEXT,
        "tick_size": UNSIGNED, "price_scale": UNSIGNED}),
    "final_price": obj(["source"], {"source": {"enum": values(FinalPriceSource)}, "observable_id": TEXT,
                                    "window_start": DATE, "window_end": DATE}),
    "delivery": obj(["delivery_style"], {"delivery_style": {"enum": values(DeliveryStyle)},
                                         "locations": {"type": "array", "items": TEXT},
                                         "grades": {"type": "array", "items": TEXT},
                                         "delivery_start": DATE, "delivery_end": DATE,
                                         "warrant_system": TEXT, "registry_id": TEXT}),
    "product": obj(["product_id", "kind", "specification_id", "commodity_id", "market_id", "economics"], {
        "product_id": TEXT,
        "kind": {"enum": ["average_price", "cash", "daily_prompt", "delivery_period", "differential", "physical"]},
        "specification_id": TEXT, "specification_version": TEXT, "commodity_id": TEXT, "market_id": TEXT,
        "venue_id": TEXT, "maturity_type": {"enum": values(MaturityType)}, "economics": REF("economics"),
        "final_price": REF("final_price"), "final_settlement": {"enum": values(FinalSettlementStyle)},
        "reference_product": TEXT, "observable_id": TEXT, "delivery": REF("delivery"),
        "assignment_method": {"enum": values(AssignmentMethod)}, "settlement_currency": CURRENCY,
        "settlement_precision": obj(["increment", "source"], {"increment": UNSIGNED, "source": TEXT}),
        "price_limits": obj([], {"absolute_move": UNSIGNED, "fraction": UNSIGNED, "floor": DECIMAL,
                                 "expansions": {"type": "array", "items": UNSIGNED}}),
        "basis": {"enum": values(DifferentialBasis)}, "benchmark_id": TEXT, "benchmark_product": TEXT,
        "delivery_period": obj(["rate", "rate_unit", "interval", "quantity_unit", "timezone"], {
            "rate": UNSIGNED, "rate_unit": TEXT, "interval": {"enum": ["hour", "day"]}, "quantity_unit": TEXT,
            "timezone": TEXT, "day_start_hour": {"type": "integer", "minimum": 0, "maximum": 23},
            "shape": obj(["name"], {"name": TEXT,
                                    "hours": {"type": "array", "items": {"type": "integer", "minimum": 0,
                                                                         "maximum": 23}},
                                    "weekdays": {"type": "array", "items": {"type": "integer", "minimum": 0,
                                                                            "maximum": 6}},
                                    "excluded_dates": {"type": "array", "items": DATE}})}),
        "conventions": obj([], {"clearing_house_id": TEXT, "timezone": TEXT,
                                "trading_day_close": {"type": "string", "pattern": "^\\d\\d:\\d\\d(:\\d\\d)?$"}}),
    }, allOf=[{"if": {"properties": {"kind": {"const": "physical"}}},
               "then": {"required": ["delivery", "assignment_method"]}},
              {"if": {"properties": {"kind": {"const": "differential"}}},
               "then": {"required": ["basis", "final_price"]}},
              {"if": {"properties": {"kind": {"const": "delivery_period"}}},
               "then": {"required": ["delivery_period"]}}]),
    "contract": obj(["product", "maturity", "events"], {
        "product": REF("product"), "maturity": TEXT, "sector": {"enum": sorted(SECTORS)},
        "sector_terms": {"type": "object"},
        "events": {"type": "object", "minProperties": 1, "additionalProperties": EVENT_DATES,
                   "propertyNames": {"pattern": "^[A-Z]{2,4}$"}}}),
}

PRICE = {"instrument_id": TEXT, "session": DATE, "price": DECIMAL, "published_at": STAMP, "received_at": STAMP,
         "kind": {"enum": values(SettlementPriceKind)}, "source": TEXT, "reason": TEXT}
DATA = {
    "futures_product": REF("product"),
    "futures_contract": REF("contract"),
    "futures_trade": obj(["contract", "account_id", "side", "contracts", "price", "executed_at"], {
        "contract": REF("contract"), "trade_id": TEXT, "account_id": TEXT, "side": {"enum": values(TradeSide)},
        "contracts": COUNT, "price": DECIMAL, "executed_at": STAMP, "trade_date": DATE, "clearing_date": DATE,
        "off_tick": {"type": "boolean"}}),
    "futures_holding": obj(["statement_id", "account_id", "instrument_id", "session", "net_contracts",
                            "received_at"], {
        "statement_id": TEXT, "account_id": TEXT, "instrument_id": TEXT, "session": DATE,
        "net_contracts": {"type": "integer"}, "received_at": STAMP, "variation": DECIMAL, "currency": CURRENCY,
        "source": TEXT}),
    "settlement_price": obj(["instrument_id", "session", "price", "published_at", "received_at"],
                            {**PRICE, "version": COUNT}),
    "settlement_correction": obj(["instrument_id", "session", "price", "published_at", "received_at", "version",
                                  "reason"], {**PRICE, "version": {"type": "integer", "minimum": 2}}),
    "margin_requirement": obj(["requirement_id", "account_id", "currency", "initial", "maintenance",
                               "effective_at", "received_at"], {
        "requirement_id": TEXT, "account_id": TEXT, "currency": CURRENCY, "initial": UNSIGNED,
        "maintenance": UNSIGNED, "effective_at": STAMP, "received_at": STAMP, "source": TEXT,
        "scope": {"enum": values(MarginScope)}, "scope_id": TEXT, "version": COUNT, "model_reference": TEXT}),
    "margin_entry": obj(["entry_id", "kind", "effective_at", "recorded_at"], {
        "entry_id": TEXT, "kind": {"enum": values(MarginEntryKind)}, "effective_at": STAMP, "recorded_at": STAMP,
        "amount": DECIMAL, "asset_id": TEXT, "cashflow_id": TEXT, "call_id": TEXT, "note": TEXT}),
    "delivery_tender": obj(["tender_id", "contract", "account_id", "contracts", "submitted_at"], {
        "tender_id": TEXT, "contract": REF("contract"), "account_id": TEXT, "contracts": COUNT,
        "submitted_at": STAMP, "withdrawable_until": STAMP}),
    "delivery_assignment": obj(["assignment_id", "tender_id", "long_account", "contracts", "assigned_at"], {
        "assignment_id": TEXT, "tender_id": TEXT, "long_account": TEXT, "contracts": COUNT, "assigned_at": STAMP,
        "reference": TEXT}),
    "cascade_map": obj(["rules"], {"rules": {"type": "array", "minItems": 1, "items": obj(
        ["rule_id", "parent_product_id", "steps"], {
            "rule_id": TEXT, "parent_product_id": TEXT, "version": COUNT, "effective_from": DATE, "source": TEXT,
            "steps": {"type": "array", "minItems": 1, "items": obj(["unit"], {
                "child_product": REF("product"), "child_product_id": TEXT, "unit": {"enum": values(CascadeUnit)},
                "span": COUNT, "count": COUNT},
                oneOf=[{"required": ["child_product"]}, {"required": ["child_product_id"]}])}})}}),
    "continuous_definition": obj(["product_id", "adjustment", "roll"], {
        "series_id": TEXT, "product_id": TEXT, "version": TEXT, "adjustment": {"enum": values(AdjustmentMethod)},
        "direction": {"enum": values(AdjustmentDirection)}, "roll_date": {"enum": values(RollDateConvention)},
        "weighting": {"enum": values(RollWeighting)}, "price_field": {"enum": values(PriceField)},
        "target_maturity_days": UNSIGNED, "description": TEXT,
        "roll": obj(["strategy_id"], {"strategy_id": TEXT,
                                      "selection_type": {"enum": values(ContractSelectionType)},
                                      "deferred_rank": COUNT, "exposure_basis": {"enum": values(RollExposureBasis)}})}),
}

schemas = ROOT / "schemas"
schemas.mkdir(parents=True, exist_ok=True)
for kind, data in DATA.items():
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://commodex.dev/schemas/futures/{kind}.schema.json",
        "title": f"Futures {kind.replace('_', ' ')} record",
        "description": "Version 1 external record. Exact values (prices, sizes, amounts) are strings.",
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


def record(kind, folder, data, recorded="2027-02-10T22:00:00Z"):
    return folder, kind, {"schema_version": "1.0.0", "record_type": kind, "source_type": "synthetic",
                          "source_id": f"SYNTHETIC.FUTURES.{folder.upper()}", "recorded_at": recorded, "data": data}


def product(pid, kind, commodity, economics, **terms):
    return {"product_id": pid, "kind": kind, "specification_id": f"SYNTHETIC.{pid}", "specification_version": "1",
            "commodity_id": commodity, "market_id": "SYNTHETIC.EXCHANGE", "economics": economics, **terms}


def economics(size, unit, currency, quote, tick, scale=None):
    data = {"contract_size": size, "size_unit": unit, "currency": currency, "quotation_unit": quote,
            "tick_size": tick}
    return {**data, "price_scale": scale} if scale else data


def contract(prod, maturity, events, sector=None, **sector_terms):
    data = {"product": prod, "maturity": maturity, "events": events}
    if sector:
        data["sector"] = sector
    if sector_terms:
        data["sector_terms"] = sector_terms
    return data


CRUDE = product("SYN-CL", "cash", "SYNTHETIC.CRUDE", economics("1000", "bbl", "USD", "USD/bbl", "0.01"),
                final_price={"source": "index_fixing", "observable_id": "SYNTHETIC.CRUDE.INDEX"},
                settlement_precision={"increment": "0.01", "source": "SYNTHETIC rule 1.1"},
                conventions={"timezone": "America/New_York", "trading_day_close": "14:30"})
CRUDE_EVENTS = {"FTD": "2025-01-02", "LTD": "2027-02-19", "FSD": "2027-02-19"}
CRUDE_MAR = contract(CRUDE, "2027-03", CRUDE_EVENTS, "energy.crude_oil", index="SYNTHETIC.CRUDE.INDEX")
CORN = product("SYN-ZC", "physical", "SYNTHETIC.CORN", economics("5000", "bu", "USD", "USc/bu", "0.25", "0.01"),
               delivery={"delivery_style": "single_window", "locations": ["SYNTHETIC.ILLINOIS"],
                         "grades": ["SYNTHETIC.NO2.YELLOW"]},
               assignment_method="oldest_long", price_limits={"absolute_move": "30", "expansions": ["45"]})
CORN_EVENTS = {"FTD": "2025-12-15", "FND": "2027-02-26", "LTD": "2027-03-12", "FSD": "2027-03-12",
               "FDD": "2027-03-01", "LDD": "2027-03-16"}
CORN_MAR = contract(CORN, "2027-03", CORN_EVENTS, "agriculture.grains",
                    crop_year={"start_month": 9, "source": "SYNTHETIC product rule 2"},
                    delivery_document="shipping_certificate")
POWER_RULES = {"rate": "1", "rate_unit": "MW", "interval": "hour", "quantity_unit": "MWh",
               "timezone": "Europe/Berlin"}


def power(pid, maturity_type):
    return product(pid, "delivery_period", "SYNTHETIC.POWER", economics("1", "MWh", "EUR", "EUR/MWh", "0.01"),
                   maturity_type=maturity_type, final_settlement="cash",
                   final_price={"source": "exchange_settlement"}, delivery_period=POWER_RULES)


BASE_MONTH, BASE_QUARTER = power("SYN-PWR-M", "monthly"), power("SYN-PWR-Q", "quarterly")

SECTOR_CONTRACTS = {
    "energy": CRUDE_MAR,
    "power_and_gas": contract(power("SYN-PWR-Y", "annual"), "Cal-2027", {"FTD": "2024-01-02", "LTD": "2026-12-28", "FSD": "2026-12-28"},
                              "power_and_gas.power", load="base", load_source="SYNTHETIC market definition"),
    "metals": contract(product("SYN-GC", "physical", "SYNTHETIC.GOLD",
                               economics("100", "ozt", "USD", "USD/ozt", "0.10"),
                               delivery={"delivery_style": "warrant_transfer", "locations": ["SYNTHETIC.VAULT"],
                                         "warrant_system": "SYNTHETIC.VAULT.WARRANTS"},
                               assignment_method="oldest_long"),
                       "2027-04", {"FTD": "2025-04-01", "FND": "2027-03-31", "LTD": "2027-04-28",
                                   "FDD": "2027-04-01", "LDD": "2027-04-30"}, "metals.precious",
                       minimum_fineness="0.995", bar_unit="ozt", vault_locations=["SYNTHETIC.VAULT"]),
    "agriculture": CORN_MAR,
    "livestock_and_dairy": contract(product("SYN-DA", "cash", "SYNTHETIC.MILK",
                                            economics("200000", "lb", "USD", "USD/cwt", "0.01", "0.01"),
                                            final_price={"source": "index_fixing",
                                                         "observable_id": "SYNTHETIC.ANNOUNCED.MILK.PRICE"}),
                                    "2027-03", {"FTD": "2025-04-01", "LTD": "2027-03-30", "FSD": "2027-03-31"},
                                    "livestock_and_dairy.dairy",
                                    announced_price="SYNTHETIC.ANNOUNCED.MILK.PRICE",
                                    announcement="SYNTHETIC: announced monthly"),
    "environmental": contract(product("SYN-EUA", "physical", "SYNTHETIC.ALLOWANCE",
                                      economics("1000", "t", "EUR", "EUR/t", "0.01"),
                                      delivery={"delivery_style": "registry_transfer",
                                                "locations": ["SYNTHETIC.REGISTRY"],
                                                "registry_id": "SYNTHETIC.UNION.REGISTRY"},
                                      assignment_method="pro_rata"),
                              "2027-12", {"FTD": "2024-12-16", "LTD": "2027-12-20", "FDD": "2027-12-23",
                                          "LDD": "2027-12-23"}, "environmental.carbon_allowances",
                              eligibility={"first_vintage": 2021, "programmes": ["SYNTHETIC.ETS"]}),
    "freight": contract(product("SYN-C5", "average_price", "SYNTHETIC.ROUTE.C5",
                                economics("1000", "t", "USD", "USD/t", "0.005"),
                                observable_id="SYNTHETIC.ROUTE.C5.INDEX"),
                        "2027-04", {"FTD": "2025-01-02", "LTD": "2027-04-30", "FSD": "2027-04-30"},
                        "freight.freight", routes=[{"route_id": "SYNTHETIC.ROUTE.C5"}],
                        route_source="SYNTHETIC index methodology"),
    "industrial": contract(product("SYN-LBR", "physical", "SYNTHETIC.LUMBER",
                                   economics("27500", "board_feet", "USD", "USD/board_feet", "0.0005"),
                                   delivery={"delivery_style": "single_window", "locations": ["SYNTHETIC.MILL"],
                                             "grades": ["SYNTHETIC.SPF.2X4"]},
                                   assignment_method="oldest_long"),
                           "2027-05", {"FTD": "2025-05-01", "FND": "2027-04-29", "LTD": "2027-05-14",
                                       "FDD": "2027-05-03", "LDD": "2027-05-28"}, "industrial.industrial",
                           material="lumber", stated_unit="board_feet"),
}

EXAMPLES = [record("futures_contract", f"sectors/{name}", data) for name, data in SECTOR_CONTRACTS.items()]
EXAMPLES += [
    record("futures_product", "records", CRUDE),
    record("futures_contract", "records", CRUDE_MAR),
    record("futures_trade", "records", {"contract": CRUDE_MAR, "trade_id": "SYN-T1", "account_id": "SYN-A1",
                                        "side": "buy", "contracts": 10, "price": "70.00",
                                        "executed_at": "2027-02-01T15:00:00Z"}),
    record("futures_holding", "records", {"statement_id": "SYN-ST-0201", "account_id": "SYN-A1",
                                          "instrument_id": "SYN-CL-2027-03", "session": "2027-02-01",
                                          "net_contracts": 10, "received_at": "2027-02-01T23:00:00Z",
                                          "variation": "5000.00", "currency": "USD"}),
    record("settlement_price", "records", {"instrument_id": "SYN-CL-2027-03", "session": "2027-02-01",
                                           "price": "70.50", "published_at": "2027-02-01T19:30:00Z",
                                           "received_at": "2027-02-01T19:31:00Z"}),
    record("settlement_correction", "records", {"instrument_id": "SYN-CL-2027-03", "session": "2027-02-01",
                                                "price": "70.40", "published_at": "2027-02-02T13:00:00Z",
                                                "received_at": "2027-02-02T13:01:00Z", "version": 2,
                                                "reason": "SYNTHETIC: corrected settlement methodology input"}),
    record("margin_requirement", "records", {"requirement_id": "SYN-IM-1", "account_id": "SYN-A1",
                                             "currency": "USD", "initial": "6000", "maintenance": "5500",
                                             "effective_at": "2027-02-01T00:00:00Z",
                                             "received_at": "2027-01-31T22:00:00Z", "scope": "contract",
                                             "scope_id": "SYN-CL-2027-03"}),
    record("margin_entry", "records", {"entry_id": "SYN-DEP-1", "kind": "deposit", "amount": "60000.00",
                                       "effective_at": "2027-02-01T14:00:00Z",
                                       "recorded_at": "2027-02-01T14:05:00Z"}),
    record("delivery_tender", "records", {"tender_id": "SYN-TN-1", "contract": CORN_MAR, "account_id": "SYN-S1",
                                          "contracts": 5, "submitted_at": "2027-02-25T22:00:00Z"}),
    record("delivery_assignment", "records", {"assignment_id": "SYN-AS-1", "tender_id": "SYN-TN-1",
                                              "long_account": "SYN-L1", "contracts": 5,
                                              "assigned_at": "2027-02-26T12:00:00Z",
                                              "reference": "SYNTHETIC clearing notice 1"}),
    record("cascade_map", "records", {"rules": [{
        "rule_id": "SYN-PWR-Y-CASCADE", "parent_product_id": "SYN-PWR-Y", "source": "SYNTHETIC product rule 4",
        "steps": [{"child_product": BASE_MONTH, "unit": "month", "span": 1, "count": 3},
                  {"child_product": BASE_QUARTER, "unit": "month", "span": 3, "count": 3}]}]}),
    record("continuous_definition", "records", {"series_id": "SYN-CL.C1.difference", "product_id": "SYN-CL",
                                                "adjustment": "difference", "direction": "backward",
                                                "roll": {"strategy_id": "SYN-ROLL-5D",
                                                         "selection_type": "next_listed_contract"}}),
]

examples = ROOT / "examples"
for folder, kind, payload in EXAMPLES:
    target = examples / folder
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{kind}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
print(len(DATA), "schemas,", len(EXAMPLES), "examples")
