"""Regression: a settlement correction for an older period must not move the carried price (plan section 1.1).

One long contract, multiplier 1,000, opening price 100.

    Period                     Price  Paid (old bug)  Correct
    Day 1                      100    0               0
    Day 2                      105    5,000           5,000
    Correction: day 1 -> 101   101    1,000           0 net (+1,000 day 1, -1,000 day 2)
    Final day                  110    9,000           5,000
    Total                             15,000          10,000
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments.cashflows.derivatives import (
    FuturesCashFlowSpec,
    FuturesPeriodSnapshot,
    FuturesSettlementKind,
    generate_futures_settlement_cashflows,
)
from commodex.instruments.cashflows.references import PartyReference

HOLDER = PartyReference(party_id="LONG", role="buyer")
CCP = PartyReference(party_id="CCP", role="clearing_house")


def spec(*periods):
    return FuturesCashFlowSpec(cashflow_id_prefix="FUT", instrument_id="FUT-1", currency="USD", holder=HOLDER,
                               clearing_house=CCP, contract_multiplier=D(1000), initial_position=D(1),
                               initial_settlement_price=D(100), periods=periods)


def day(pid, n, price, kind=FuturesSettlementKind.DAILY_MTM, **extra):
    return FuturesPeriodSnapshot(period_id=pid, settlement_date=date(2027, 1, n), payment_date=date(2027, 1, n + 1),
                                 settlement_price=D(price), kind=kind, **extra)


def amounts(result):
    return [cf.signed_amount for cf in result.cashflows]


def test_correction_of_an_older_day_pays_nothing_net_and_keeps_the_carried_price() -> None:
    result = generate_futures_settlement_cashflows(spec(
        day("D1", 1, "100"), day("D2", 2, "105"),
        day("C1", 3, "101", FuturesSettlementKind.CORRECTION, corrects_period_id="D1",
            prior_settled_price_for_correction=D(100)),
        day("D3", 4, "110", FuturesSettlementKind.FINAL_EXPIRY)))
    assert amounts(result) == [D(0), D(5000), D(1000), D(-1000), D(5000)]
    assert result.cumulative_variation_settled == D(10000)
    assert result.closing_position == D(1)


def test_correction_of_the_latest_day_moves_the_carried_price() -> None:
    result = generate_futures_settlement_cashflows(spec(
        day("D1", 1, "100"), day("D2", 2, "105"),
        day("C1", 3, "106", FuturesSettlementKind.CORRECTION, corrects_period_id="D2"),
        day("D3", 4, "110", FuturesSettlementKind.FINAL_EXPIRY)))
    assert amounts(result) == [D(0), D(5000), D(1000), D(4000)]
    assert result.cumulative_variation_settled == D(10000)


def test_correction_without_a_named_period_still_corrects_the_latest() -> None:
    result = generate_futures_settlement_cashflows(spec(
        day("D1", 1, "100"), day("D2", 2, "105"),
        day("C1", 3, "106", FuturesSettlementKind.CORRECTION, prior_settled_price_for_correction=D(105)),
        day("D3", 4, "110")))
    assert result.cumulative_variation_settled == D(10000)


def test_correction_uses_the_position_at_the_corrected_close_and_rejects_a_stale_prior() -> None:
    from commodex.instruments.cashflows.margin.variation_margin import TradeFill

    result = generate_futures_settlement_cashflows(spec(
        day("D1", 1, "100", trades=(TradeFill(trade_id="T", quantity_delta=D(2), trade_price=D(100)),)),
        day("D2", 2, "105", trades=(TradeFill(trade_id="U", quantity_delta=D(-3), trade_price=D(104)),)),
        day("C1", 3, "101", FuturesSettlementKind.CORRECTION, corrects_period_id="D1"),
        day("D3", 4, "110")))
    # Day 1 closed at 3 contracts: +3,000 for day 1, -3,000 for day 2 (opened with 3).
    assert amounts(result)[2:4] == [D(3000), D(-3000)]
    with pytest.raises(ValueError, match="prior"):
        generate_futures_settlement_cashflows(spec(
            day("D1", 1, "100"), day("D2", 2, "105"),
            day("C1", 3, "101", FuturesSettlementKind.CORRECTION, corrects_period_id="D1",
                prior_settled_price_for_correction=D(99))))
    with pytest.raises(ValueError, match="unknown"):
        generate_futures_settlement_cashflows(spec(
            day("D1", 1, "100"), day("C1", 3, "101", FuturesSettlementKind.CORRECTION, corrects_period_id="DX")))
