"""Swap reference data and adapters (section 22): schemas, synthetic examples and record conversion."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from importlib.resources import files
from pathlib import Path

import pytest

from commodex.instruments.swaps.adapters.clearing_records import (
    clearing_instruction,
    netting_statement,
)
from commodex.instruments.swaps.adapters.collateral_records import (
    read_collateral_records,
)
from commodex.instruments.swaps.adapters.confirmations import confirm_from_record
from commodex.instruments.swaps.adapters.fixing_records import (
    fixings_known_at,
    published_fixings,
)
from commodex.instruments.swaps.adapters.records import (
    RECORD_TYPES,
    adapt_record,
    get_schema,
    load_record,
)
from commodex.instruments.swaps.adapters.trade_records import (
    swap_from_record,
    trade_from_record,
)
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.enums import ConfirmationStatus
from commodex.instruments.swaps.exceptions import SwapValidationError
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.lifecycle import SwapVersionHistory
from commodex.instruments.swaps.registry import SECTORS
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.sectors.common import SectorSwap
from commodex.instruments.swaps.settlement import netting_groups
from commodex.instruments.swaps.settlement.statements import reconcile_statement

pytest.importorskip("jsonschema")

ROOT = Path(str(files("commodex.instruments.swaps").joinpath("reference_data")))
EXAMPLES = sorted((ROOT / "examples").rglob("*.json"))
REPO = Path(__file__).resolve().parents[3]


def example(folder: str, kind: str) -> dict:
    return json.loads((ROOT / "examples" / folder / f"{kind}.json").read_text(encoding="utf-8"))


def month(m: int) -> list[date]:
    from test_settlement import month as weekdays_of

    return weekdays_of(m)


sys.path.insert(0, str(Path(__file__).parent))


class TestReferenceData:
    def test_every_record_type_has_a_schema_and_an_example(self) -> None:
        assert len(RECORD_TYPES) == 13
        kinds = {json.loads(p.read_text(encoding="utf-8"))["record_type"] for p in EXAMPLES}
        assert kinds == set(RECORD_TYPES)
        for kind in RECORD_TYPES:
            assert get_schema(kind)["properties"]["record_type"] == {"const": kind}

    @pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: f"{p.parent.name}/{p.stem}")
    def test_every_example_adapts_and_is_labelled_synthetic(self, path) -> None:
        record = load_record(path.read_text(encoding="utf-8"))
        assert record.synthetic and record.source_id.startswith("SYNTHETIC.")
        metadata = getattr(getattr(record.value, "swap", record.value), "metadata", None)
        if metadata is not None:
            assert "synthetic" in metadata.tags

    def test_one_example_per_sector_module_wrapped_in_its_sector(self) -> None:
        sectors = sorted((ROOT / "examples" / "sectors").iterdir())
        assert [p.name for p in sectors] == ["agriculture", "environmental", "freight", "gas_and_lng",
                                             "industrial", "metals", "oil_and_products", "power"]
        for folder in sectors:
            record = load_record((folder / "swap.json").read_text(encoding="utf-8"))
            assert isinstance(record.value, SectorSwap) and record.sector in SECTORS

    def test_the_packaged_schemas_match_the_generator(self, tmp_path) -> None:
        script = REPO / "scripts" / "swaps" / "generate_reference_data.py"
        subprocess.run([sys.executable, "-I", str(script), str(tmp_path)], check=True, capture_output=True)
        for kind in RECORD_TYPES:
            generated = json.loads((tmp_path / "schemas" / f"{kind}.schema.json").read_text(encoding="utf-8"))
            assert generated == get_schema(kind), kind
        for path in EXAMPLES:
            relative = path.relative_to(ROOT)
            assert json.loads((tmp_path / relative).read_text(encoding="utf-8")) == json.loads(
                path.read_text(encoding="utf-8")), relative


class TestEnvelope:
    def test_a_synthetic_record_needs_a_synthetic_source(self) -> None:
        payload = example("records", "swap_schedule")
        payload["source_id"] = "REAL.SOURCE"
        with pytest.raises(SwapValidationError, match="SYNTHETIC"):
            adapt_record(payload)

    def test_unknown_fields_and_inexact_numbers_are_refused(self) -> None:
        payload = example("records", "swap_leg")
        payload["data"]["price_rule"]["surprise"] = 1
        with pytest.raises(SwapValidationError, match="surprise"):
            adapt_record(payload)
        payload = example("records", "fixing")
        payload["data"]["value"] = 78.0
        with pytest.raises(SwapValidationError):
            adapt_record(payload)

    def test_duplicate_json_keys_are_refused(self) -> None:
        with pytest.raises(SwapValidationError, match="Duplicate"):
            load_record('{"record_type": "fixing", "record_type": "fixing"}')

    def test_a_record_that_the_swap_would_reject_is_refused(self) -> None:
        payload = example("records", "swap")
        payload["data"]["swap"]["termination_date"] = "2026-06-30"  # before the effective date
        with pytest.raises(SwapValidationError):
            adapt_record(payload)

    def test_identifiers_and_timestamps_are_kept_for_reporting(self) -> None:
        record = adapt_record(example("records", "swap_trade"))
        assert record.instrument_id == "SYN-SWP-CRUDE-Q1" and record.value.trade_id == "SYN-T-1"
        assert record.recorded_at == datetime(2026, 12, 1, 18, tzinfo=UTC)
        assert record.available_at == record.recorded_at  # executed_at is earlier


class TestAdapters:
    def test_trade_records_and_confirmation(self) -> None:
        trade = trade_from_record(example("records", "swap_trade"))
        assert str(trade.parties["fixed_payer"].party_id) == "SYNTHETIC.BANK"
        result = confirm_from_record(trade, example("records", "swap_trade"))
        assert result.status is ConfirmationStatus.MATCHED and result.confirmation_reference.startswith("SYNTHETIC")
        changed = example("records", "swap_trade")
        changed["data"]["instrument"]["legs"][0]["price_rule"]["fixed_price"] = "71"
        mismatch = confirm_from_record(trade, changed)
        assert mismatch.status is ConfirmationStatus.MISMATCHED
        assert any("fixed_price" in m.path for m in mismatch.mismatches)
        with pytest.raises(SwapValidationError, match="swap_trade"):
            trade_from_record(example("records", "fixing"))

    def test_fixings_use_the_latest_version_received_by_the_cutoff(self) -> None:
        first = example("records", "fixing")
        revised = json.loads(json.dumps(first))
        revised["data"].update(value="78.50", version=2, published_at="2027-01-05T09:00:00Z",
                               received_at="2027-01-05T09:01:00Z")
        revised["recorded_at"] = "2027-01-05T09:01:00Z"
        fixings = published_fixings([first, revised])
        before = fixings_known_at(fixings, known_at=datetime(2027, 1, 4, 23, tzinfo=UTC))
        after = fixings_known_at(fixings, known_at=datetime(2027, 1, 5, 12, tzinfo=UTC))
        assert before["SYNTHETIC.DATED"][date(2027, 1, 4)] == D("78.00")
        assert after["SYNTHETIC.DATED"][date(2027, 1, 4)] == D("78.50")

    def test_collateral_and_clearing_records(self) -> None:
        (record,) = read_collateral_records([example("records", "collateral_record")])
        assert record.amount == D(250000) and record.agreement_id == "SYNTHETIC.CSA.1"
        instruction = clearing_instruction(example("records", "clearing_record"))
        history = SwapVersionHistory.start(swap_from_record(example("records", "swap")),
                                           recorded_at=datetime(2026, 12, 1, 18, tzinfo=UTC))
        trade = trade_from_record(example("records", "swap_trade"))
        trade = type(trade)(trade_id=trade.trade_id, instrument=history.instrument, executed_at=trade.executed_at,
                            parties=trade.parties)
        cleared = instruction.apply(history, (), trade=trade)
        assert {str(t.cleared_with.party_id) for t in cleared.cleared} == {"SYNTHETIC.CCP"}

    def test_a_netting_statement_reconciles_against_the_swaps_own_group(self) -> None:
        swap = swap_from_record(example("sectors/oil_and_products", "swap")).swap
        days = month(1)
        fixings = {"SYNTHETIC.DATED": dict.fromkeys(days, D(78))}
        resolved = resolve_swap(swap, SwapContext(as_of=datetime(2027, 2, 2, 18, tzinfo=UTC)),
                                SwapResolutionInputs(market=LegInputs(fixings=fixings)))
        groups = netting_groups(swap, amounts=tuple(p.amount for p in resolved.periods if p.amount is not None))
        statement = netting_statement(example("records", "netting_group"))
        assert reconcile_statement(statement, groups) == ()
        wrong = netting_statement({**example("records", "netting_group"),
                                   "data": {**example("records", "netting_group")["data"], "net_amount": "81000.00"}})
        assert [d.field for d in reconcile_statement(wrong, groups)] == ["net_amount"]

    def test_a_formula_leg_round_trips_and_resolves_its_lagged_price(self) -> None:
        from test_pipeline_scenarios import amounts, trade, when
        from test_pricing import weekdays

        swap = adapt_record(example("formulas", "swap")).value
        (rule,) = [leg.price_rule for leg in swap.legs if leg.leg_id == "FORMULA"]
        (component,) = rule.formula.components
        assert (component.weight, component.floor, component.cap) == (D("0.14"), D(40), D(120))
        assert (component.lag_months, component.window_months, component.hold_months) == (1, 6, 3)
        for brent, price in ((D(80), D("11.70")), (D(30), D("6.10")), (D(150), D("17.30"))):  # inside, floor, cap
            fixings = dict.fromkeys(weekdays(date(2026, 9, 1), date(2027, 2, 28)), brent)
            resolved = resolve_swap(trade(swap), when(2027, 7, 31), SwapResolutionInputs(
                market=LegInputs(fixings={"SYNTHETIC.BRENT": fixings})))
            assert {p.average for p in resolved.leg_periods("FORMULA")} == {price}
            assert amounts(resolved) == [abs(price - D(11)) * 100000] * 3

    def test_a_synthetic_product_is_labelled_in_its_metadata_not_its_description(self) -> None:
        record = example("records", "swap_product")
        product = adapt_record(record).value
        assert product.description == record["data"]["description"]
        assert "synthetic" in product.metadata.tags

    def test_lifecycle_instructions_apply_through_the_lifecycle_functions(self) -> None:
        swap = swap_from_record(example("records", "swap"))
        history = SwapVersionHistory.start(swap, recorded_at=datetime(2026, 12, 1, 18, tzinfo=UTC))
        statuses = history.determine(None, as_of=date(2027, 2, 20))
        amended = adapt_record(example("records", "amendment")).value.apply(history, statuses)
        assert amended.latest.version == 2
        march = [p for p in amended.instrument.periods("FIXED") if p.accrual_start == date(2027, 3, 1)]
        assert march[0].quantity == D(12000)
        termination = adapt_record(example("records", "termination")).value
        booked = trade_from_record(example("records", "swap_trade"))
        trade = type(booked)(trade_id=booked.trade_id, instrument=swap, executed_at=booked.executed_at,
                             parties=booked.parties)
        outcome = termination.apply(history, statuses, trade=trade)
        assert outcome.history.latest.version == 2 and outcome.cashflows


def test_the_packaged_reference_data_loads_every_example() -> None:
    from commodex.instruments.swaps import reference_data as rd

    assert len(rd.example_paths()) == len(EXAMPLES) and len(rd.schema_names()) == 13
    assert rd.example_paths("formulas") == ("examples/formulas/swap.json",)
    for path in rd.example_paths():
        assert rd.load_example(path).source_id.startswith("SYNTHETIC")
