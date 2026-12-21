"""Run the public examples against independent synthetic contract expectations."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from runpy import run_path

import pytest

from commodex.instruments.spot.environmental import CarbonOffsetSpot


@pytest.fixture(scope="module")
def examples():
    return run_path(str(Path(__file__).resolve().parents[3] / "examples" / "spot.py"))


@pytest.fixture(scope="module")
def results(examples):
    return {name: run() for name, run in examples["EXAMPLES"].items()}


@pytest.mark.parametrize("name,expected", [
    ("fixed_crude", 75000), ("benchmark_crude", 7620000), ("provisional_lng", 147),
    ("within_day_gas", 600), ("day_ahead_power", 11500), ("negative_power", -4600),
    ("warehouse_copper", 200000), ("allocated_gold", 199000),
    # 21.6 payable tonnes at 8,000 less 900 treatment and 1,080 refining.
    ("concentrate", 170820), ("wheat", Decimal("51.60")), ("milk", 29),
    ("livestock_auction", 3000), ("fertiliser", 30000), ("allowance", 500),
    ("offset", 500), ("renewable", 500), ("fx", 67500),
])
def test_resolved_obligations(results, name, expected):
    result = results[name]
    assert result.is_resolved and not result.unresolved_requirements
    assert len(result.obligations) == 1 + len(result.cashflows)
    assert sum(flow.amount.value for flow in result.cashflows) == abs(expected)
    for flow in result.cashflows:
        assert flow.currency == ("EUR" if name == "fx" else "USD")
        assert flow.payer.party_id == ("SELLER" if expected < 0 else "BUYER")
        assert flow.receiver.party_id == ("BUYER" if expected < 0 else "SELLER")
    assert sum(e.event_type == "payment_due" for e in result.lifecycle) == len(result.cashflows)


def test_cargoes(results):
    assert results["fixed_crude"].reconciliation.is_complete
    linked = results["benchmark_crude"]
    assert linked.pricing.unit_price == Decimal("76.20")
    assert any(e.event_type == "fixing" for e in linked.lifecycle)
    lng = results["provisional_lng"]
    assert lng.quantities.selected("loaded").value == 100
    assert lng.quantities.selected("discharged").value == 98
    assert lng.quantities.payable.value == 4900
    assert lng.payments[0].obligation.invoice_id == "PROVISIONAL"
    assert [f.amount.value for f in lng.cashflows] == [100, 47]
    assert lng.reconciliation.is_complete


@pytest.mark.parametrize("name,hours,mwh", [
    ("within_day_gas", 3, 30), ("day_ahead_power", 23, 230), ("negative_power", 23, 230),
])
def test_calendar_delivery(results, name, hours, mwh):
    result = results[name]
    dates = result.instrument.dates
    assert dates.delivery_completion - dates.delivery_commencement == timedelta(hours=hours)
    assert result.quantities.contracted.unit == "MWh"
    assert result.quantities.payable == mwh


def test_title_and_measured_quantities(results):
    copper = results["warehouse_copper"]
    assert copper.reconciliation.is_complete and copper.delivery.title_reference == "TITLE"
    assert results["allocated_gold"].quantities.payable.value == Decimal("99.5")
    assert results["wheat"].quantities.payable.value == 516
    auction = results["livestock_auction"]
    assert auction.source_contract.award.quantity == auction.quantities.selected("delivered").value == 1000


def test_registry_confirmations(examples, results):
    for name in ("allowance", "offset", "renewable"):
        result = results[name]
        assert result.delivery.state.entitlement_transferred
        assert result.reconciliation.is_complete
        assert result.payoffs[0].registry_reference == "REG"
    with pytest.raises(ValueError, match="Vintage"):
        examples["certificate"](CarbonOffsetSpot, "tCO2e", vintage=2024)


def test_partial_balances(results):
    result = results["partial"]
    assert result.status == "partially_resolved"
    assert result.settlement.progress.outstanding_quantity == 600
    positions = result.reconciliation.monetary.obligation_positions
    assert positions[result.cashflows[0].cashflow_id].outstanding_amount == 45000
    assert not result.reconciliation.is_complete


def test_rejection_blocks_release(results):
    result = results["rejected"]
    assert result.status == "partially_resolved"
    assert "acceptance" in result.reconciliation.payment_blocks
    assert result.delivery.state.records[0].rejected_quantity == 1000
    assert result.settlement.progress.outstanding_quantity == 1000
    event = result.settlement.events[-1]
    assert event.event_type == "delivery_failure" and event.rule_id == "REPLACE"
    assert event.payload["replacement_obligation_id"] == "NEW-CARGO"
