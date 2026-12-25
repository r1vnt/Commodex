"""Factory, registry, normalisation, validation, adapters and reference data (sections 23 and 24)."""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from decimal import Decimal as D

import pytest

from commodex.core.calendar.prompts import YearResolutionContext
from commodex.core.calendar.rolling.types import RollStrategySpec
from commodex.instruments import futures as fu
from commodex.instruments.base.enums import VerificationStatus
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.futures import continuous as fcn
from commodex.instruments.futures import delivery as fd
from commodex.instruments.futures import exceptions as fe
from commodex.instruments.futures import market_data as md
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import reference_data as rd
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures import validation as fv
from commodex.instruments.futures.adapters import records as ar
from commodex.instruments.futures.factory import FuturesFactory
from commodex.instruments.futures.normalisation import (
    normalise_unit,
    parse_maturity,
    to_quoted_price,
    to_settlement_price,
)
from commodex.instruments.futures.quotation.settlement_precision import (
    SettlementPrecision,
)
from commodex.instruments.futures.registry import SECTORS, sector_class
from commodex.instruments.futures.sectors.common import SectorContract

from .test_expiry import BRENT, BRENT_PRODUCT, CCP, CORN, HOLDER, session, trade, utc
from .test_generation import holding_at, inputs
from .test_resolution import PRICES, brent_ledger, ctx

pytest.importorskip("jsonschema")

EVENTS = {"FTD": date(2025, 1, 2), "LTD": date(2027, 2, 19), "FSD": date(2027, 2, 19)}


class TestNormalisation:
    @pytest.mark.parametrize("text", ["2027-12", "202712", "Dec-27", "DEC2027", "Z7", "Z27"])
    def test_month_spellings(self, text) -> None:
        context = YearResolutionContext(reference_date=date(2026, 6, 1))
        assert parse_maturity(text, context=context).name == "2027-12"

    def test_quarters_days_and_calendar_years(self) -> None:
        assert parse_maturity("Q1-2027").name == "Q1-2027" == parse_maturity("2027-Q1").name
        assert parse_maturity("2027-03-17").maturity_type is fu.MaturityType.DAILY
        year = parse_maturity("Cal-2027")
        assert (year.maturity_type, year.start, year.end, year.name) == (
            fu.MaturityType.ANNUAL, date(2027, 1, 1), date(2027, 12, 31), "Cal-2027")
        assert parse_maturity("2027", maturity_type="annual") == year
        with pytest.raises(fe.InvalidMaturityError, match="bare year"):
            parse_maturity("2027")  # not assumed to be a calendar year for a monthly product

    def test_short_years_need_a_reference_date_and_chain_positions_are_refused(self) -> None:
        with pytest.raises(fe.InvalidMaturityError, match="YearResolutionContext"):
            parse_maturity("Z7")
        with pytest.raises(fe.InvalidMaturityError, match="chain position"):
            parse_maturity("front")
        assert issubclass(fe.InvalidMaturityError, fe.FuturesValidationError)

    def test_units_and_price_scales(self) -> None:
        assert normalise_unit("Barrels") == "bbl"
        assert to_settlement_price(D("450.25"), CORN.economics) == D("4.5025")  # cents to dollars
        assert to_quoted_price(D("4.5025"), CORN.economics) == D("450.25")


class TestFactoryAndRegistry:
    def test_contract_and_trade(self) -> None:
        future = FuturesFactory.contract(BRENT_PRODUCT, maturity="Mar-2027", events=EVENTS)
        assert future.maturity.name == "2027-03" and future.last_trading_date == date(2027, 2, 19)
        args = {"side": "buy", "contracts": 10, "price": D("70.00"), "account_id": "A1",
                "executed_at": utc(2027, 2, 1, 15)}
        first, again = FuturesFactory.trade(future, **args), FuturesFactory.trade(future, **args)
        assert first.trade_id == again.trade_id and first.trade_id.startswith("T-")  # deterministic id
        with pytest.raises(fu.FuturesValidationError, match="lifecycle or its event dates"):
            FuturesFactory.contract(BRENT_PRODUCT, maturity="2027-03")
        with pytest.raises(fu.UnsupportedFuturesTypeError, match="Unknown product kind"):
            FuturesFactory.product(kind="weather")

    def test_spread_series_and_sector(self) -> None:
        near = FuturesFactory.contract(BRENT_PRODUCT, maturity="2027-03", events=EVENTS)
        far = FuturesFactory.contract(BRENT_PRODUCT, maturity="2027-04", events={**EVENTS, "LTD": date(2027, 3, 19),
                                                                                 "FSD": date(2027, 3, 19)})
        spread = FuturesFactory.calendar_spread(near, far)
        assert spread.buyer_buys == "near" and "not a venue rule" in spread.definition.sign.source
        series = FuturesFactory.continuous(BRENT_PRODUCT, strategy=RollStrategySpec(strategy_id="R"),
                                           adjustment="difference")
        assert series.adjustment is fcn.AdjustmentMethod.DIFFERENCE and series.series_id.endswith("difference")
        assert len(SECTORS) == 19 and "energy.crude_oil" in SECTORS
        with pytest.raises(fu.InvalidFuturesContractError, match="settles against index_fixing"):
            FuturesFactory.sector("energy.crude_oil", near)  # sector rules still apply through the factory
        indexed = rd.load_example("examples/sectors/energy/futures_contract.json").value.contract
        crude = FuturesFactory.sector("energy.crude_oil", indexed,
                                       index=BenchmarkReference(benchmark_id="SYNTHETIC.CRUDE.INDEX"))
        assert isinstance(crude, sector_class("energy.crude_oil"))


class TestSettlementPrecision:
    def test_settlement_grid_is_separate_from_the_trading_tick(self) -> None:
        grid = SettlementPrecision(increment=D("0.001"), source="SYNTHETIC rule 6")
        assert grid.is_on_grid(D("70.125")) and not BRENT.economics.is_on_tick(D("70.125"))
        assert grid.round(D("70.1255")) == D("70.126")
        with pytest.raises(fu.InvalidFuturesPriceError, match="0.001"):
            grid.check(D("70.1251"))


class TestValidation:
    def test_a_contract_awaiting_its_final_price_is_valid(self) -> None:
        report = fv.validate_contract(BRENT)
        assert report.valid
        prices = fv.validate_settlement_prices(BRENT, PRICES)
        assert prices.valid and prices.of("missing_data")  # no settlement grid stated: noted, not invalid

    def test_off_tick_trades_are_refused_unless_marked(self) -> None:
        with pytest.raises(fe.InvalidTickError):
            trade(BRENT, "T9", "A1", "buy", 1, "70.005", utc(2027, 1, 27, 15))
        marked = fu.FuturesTrade(trade_id="T9", instrument=BRENT, account_id="A1", side="buy", contracts=1,
                                 price=D("70.005"), executed_at=utc(2027, 1, 27, 15), off_tick=True)
        assert fv.validate_trade(marked).complete  # e.g. a TAS fill priced off the grid by rule

    def test_settlement_prices_use_the_settlement_grid(self) -> None:
        terms = dataclasses.replace(BRENT.settlement_terms,
                                    settlement_precision=SettlementPrecision(increment=D("0.50"), source="SYN"))
        report = fv.validate_settlement_prices(dataclasses.replace(BRENT, settlement_terms=terms), PRICES)
        assert [f.subject.split("@")[1] for f in report.of("invalid_terms")] == ["2027-01-28v1", "2027-01-29v1"]

    def test_ledger_conflicts_and_missing_prices_are_kept_apart(self) -> None:
        ledger = brent_ledger()
        wrong = fu.FuturesHolding(holding_id="H1", account_id="A1", instrument=BRENT, as_of=utc(2027, 1, 28, 22),
                                  long_contracts=3)
        report = fv.validate_ledger(ledger, BRENT, as_of=utc(2027, 1, 28, 22), holdings=[wrong])
        assert [f.kind for f in report.findings] == [fv.FindingKind.CONFLICTING] and not report.valid
        partial = fs.SettlementPriceBook.of([p for p in PRICES.prices if p.session.day != 28])
        chain = fs.build_chain(chain_id="CH", instrument=BRENT, account_id="A1", holder=HOLDER, clearing_house=CCP,
                               sessions=[session(27), session(28), session(29, True)], prices=partial,
                               ledger=ledger, known_at=utc(2027, 1, 30))
        report = fv.validate_chain(chain, partial)
        kinds = {f.kind for f in report.findings}
        assert report.valid and not report.complete
        assert kinds == {fv.FindingKind.MISSING_DATA, fv.FindingKind.UNRESOLVED}  # the 28th missing, the 29th waits

    def test_tenders_never_exceed_the_short_holding(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"S": "net", "L1": "net"})
        for t in (trade(CORN, "T1", "S", "sell", 2, "450", utc(2027, 2, 1)),
                  trade(CORN, "T2", "L1", "buy", 2, "450", utc(2027, 2, 1))):
            ledger = ledger.record_trade(t)
        book = fd.TenderBook(instrument=CORN, tenders=(fd.DeliveryTender(
            tender_id="N1", instrument=CORN, account_id="S", contracts=3, submitted_at=utc(2027, 2, 26)),))
        report = fv.validate_tenders(book, ledger, at=utc(2027, 2, 26, 13))
        assert report.of("invalid_terms") and report.of("unresolved")
        with pytest.raises(fe.InvalidTenderError, match="3 contracts tendered against 2 short"):
            report.raise_for_errors()

    def test_ratio_series_refuse_non_positive_prices(self) -> None:
        series = FuturesFactory.continuous("BRN", strategy=RollStrategySpec(strategy_id="R"), adjustment="ratio")
        negative = dataclasses.replace(PRICES.prices[0], price=D("-37.63"))
        report = fv.validate_series(series, [negative, *PRICES.prices[1:]])
        with pytest.raises(fe.InvalidSeriesAdjustmentError, match="choose difference or unadjusted"):
            report.raise_for_errors()
        assert fv.validate_series(FuturesFactory.continuous("BRN", strategy=RollStrategySpec(strategy_id="R"),
                                                            adjustment="difference"), [negative]).complete

    def test_exception_hierarchy(self) -> None:
        for name in ("InvalidMaturityError", "AmbiguousContractSymbolError", "ContractNotListedError",
                     "ContractExpiredError", "InvalidTickError", "IncompatibleOffsetError", "InvalidTenderError",
                     "InvalidCascadeError", "InvalidSeriesAdjustmentError"):
            assert issubclass(getattr(fe, name), fe.FuturesValidationError), name
        for name in ("MissingSettlementPriceError", "BrokenSettlementChainError", "InvalidSettlementCorrectionError",
                     "OpenHoldingAfterExpiryError", "AssignmentMismatchError"):
            assert issubclass(getattr(fe, name), fe.FuturesResolutionError), name


class TestValuationSearch:
    def test_valuation_reads_a_market_price_from_a_price_set(self) -> None:
        prices = md.FuturesPriceSet.of([
            *md.from_settlement_book(PRICES, str(BRENT.instrument_id)),
            md.last_price(str(BRENT.instrument_id), "70.30", traded_at=utc(2027, 1, 28, 21),
                          received_at=utc(2027, 1, 28, 21), source="SYNTHETIC")])
        values = md.valuation_inputs(holding_at(utc(2027, 1, 28, 22)), ctx(utc(2027, 1, 28, 22)), inputs(),
                                     market_price=prices)
        assert (values.market_price, values.market_source) == (D("70.30"), "last_price")
        settled = md.valuation_inputs(holding_at(utc(2027, 1, 28, 22)), ctx(utc(2027, 1, 28, 22)), inputs(),
                                      market_price=prices, market_fields=("daily_settlement",))
        assert (settled.market_price, settled.market_source) == (D("69.80"), "daily_settlement")


class TestAdaptersAndReferenceData:
    def test_every_example_is_synthetic_and_adapts(self) -> None:
        paths = rd.example_paths()
        assert len(rd.example_paths("sectors")) == 8 and len(rd.schema_names()) == 12
        for path in paths:
            record = rd.load_example(path)
            assert record.synthetic and record.source_id.startswith("SYNTHETIC."), path
            value = record.value
            instrument = getattr(value, "instrument", None) or getattr(value, "contract", None) or value
            if isinstance(instrument, fu.FuturesInstrument):
                assert instrument.metadata.verification_status is VerificationStatus.SYNTHETIC
                assert "synthetic" in instrument.metadata.tags
        records = [rd.load_example(p) for p in rd.example_paths("sectors")]
        assert all(isinstance(r.value, SectorContract) and r.instrument_id for r in records)
        sectors = {r.sector.split(".")[0] for r in records}
        assert sectors == {"energy", "power_and_gas", "metals", "agriculture", "livestock_and_dairy",
                           "environmental", "freight", "industrial"}

    def test_records_are_checked_before_anything_is_built(self) -> None:
        payload = rd.load("examples/records/futures_trade.json")
        payload = json.loads(json.dumps(payload, default=str))
        with pytest.raises(fu.FuturesValidationError, match="SYNTHETIC"):
            ar.adapt_record({**payload, "source_id": "BROKER.FEED"})
        with pytest.raises(fu.FuturesValidationError, match="contracts"):
            ar.adapt_record({**payload, "data": {**payload["data"], "contracts": 0}})
        with pytest.raises(fu.FuturesValidationError, match="Unknown futures record type"):
            ar.get_schema("futures_weather")
        with pytest.raises(fu.FuturesValidationError, match="Duplicate"):
            ar.load_record('{"record_type": "futures_trade", "record_type": "futures_trade"}')
        user = ar.adapt_record({**payload, "source_type": "user_defined", "source_id": "DESK.1"})
        assert user.value.instrument.metadata.verification_status is VerificationStatus.USER_DEFINED

    def test_corrections_need_a_later_version_and_a_reason(self) -> None:
        payload = json.loads(json.dumps(rd.load("examples/records/settlement_correction.json"), default=str))
        assert ar.adapt_record(payload).value.version == 2
        with pytest.raises(fu.FuturesValidationError):
            ar.adapt_record({**payload, "data": {**payload["data"], "version": 1}})

    def test_unknown_sector_is_refused(self) -> None:
        payload = json.loads(json.dumps(rd.load("examples/records/futures_contract.json"), default=str))
        with pytest.raises(fu.FuturesValidationError):
            ar.adapt_record({**payload, "data": {**payload["data"], "sector": "energy.weather"}})


def _record(path):
    return json.loads(json.dumps(rd.load(path), default=str))


class TestRecordFormatExtensions:
    def test_sector_terms_are_applied_through_the_sector_class(self) -> None:
        payload = _record("examples/sectors/metals/futures_contract.json")
        gold = ar.adapt_record(payload).value
        assert gold.minimum_fineness == D("0.995") and gold.vault_locations == frozenset({"SYNTHETIC.VAULT"})
        with pytest.raises(fu.FuturesValidationError, match="has no terms"):
            ar.adapt_record({**payload, "data": {**payload["data"], "sector_terms": {"colour": "yellow"}}})
        bare = {k: v for k, v in payload["data"].items() if k != "sector_terms"}
        with pytest.raises(fu.FuturesValidationError, match="minimum_fineness"):
            ar.adapt_record({**payload, "data": bare})  # the sector's own required terms still apply

    def test_cascade_children_by_id_need_the_products_supplied(self) -> None:
        payload = _record("examples/records/cascade_map.json")
        steps = payload["data"]["rules"][0]["steps"]
        month = ar.adapt_record(payload).value.rules[0].steps[0].child_product
        steps[0] = {"child_product_id": "SYN-PWR-M", "unit": "month", "span": 1, "count": 3}
        with pytest.raises(fu.FuturesRegistryLookupError, match="not supplied"):
            ar.adapt_record(payload)
        resolved = ar.adapt_record(payload, products={"SYN-PWR-M": month})
        assert resolved.value.rules[0].steps[0].child_product.product_id == "SYN-PWR-M"

    def test_differential_and_delivery_period_products(self) -> None:
        base = _record("examples/records/futures_product.json")
        differential = {**base["data"], "product_id": "SYN-WTI-BASIS", "kind": "differential",
                        "basis": "location", "benchmark_id": "SYNTHETIC.CRUDE.INDEX",
                        "final_price": {"source": "period_average", "observable_id": "SYNTHETIC.BASIS.INDEX"}}
        product = ar.adapt_record({**base, "data": differential}).value
        assert product.variant("differential").basis.value == "location"
        power = _record("examples/sectors/power_and_gas/futures_contract.json")
        year = ar.adapt_record(power).value.contract
        assert year.economics.contract_size == D(8760)  # 1 MW x the 8,760 hours of 2027
