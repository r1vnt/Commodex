"""Position rolls: plans, linked executions, states and costs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from commodex.core.calendar.rolling.roll_states import (
    get_completed_steps,
    get_roll_progress,
)
from commodex.core.calendar.rolling.types import (
    ContractWeight,
    ExposureTransfer,
    RollSchedule,
    RollStep,
)
from commodex.core.calendar.types import IntervalSet, TimeInterval
from commodex.instruments import futures as fu
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import rolling as fr
from commodex.instruments.futures.exceptions import FuturesError
from commodex.instruments.observables.types import CommodityReference

from .test_expiry import BRENT, BRENT_PRODUCT, MARKET, listed, spec, trade, utc

APRIL = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 4), FTD=date(2026, 1, 5), LTD=date(2027, 2, 26))
MAY_SUSPENDED = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 5), FTD=date(2026, 1, 5),
                       SUSP=date(2027, 1, 15), LTD=date(2027, 3, 31))
JUNE_PROJECTED = listed(BRENT_PRODUCT, fu.FuturesMaturity.monthly(2027, 6))
MINI = listed(fc.cash_settled_product(
    product_id="BZM", specification=spec("BRENT.MINI"), commodity=CommodityReference(commodity_id="BRENT"),
    market_reference=MARKET, economics=fu.ContractEconomics(contract_size=500, size_unit="bbl", currency="USD",
                                                            quotation_unit="USD/bbl", tick_size=D("0.01"))),
    fu.FuturesMaturity.monthly(2027, 4), FTD=date(2026, 1, 5), LTD=date(2027, 2, 26))

M, N = str(BRENT.instrument_id), str(APRIL.instrument_id)
INSTRUMENTS = {str(i.instrument_id): i for i in (BRENT, APRIL, MAY_SUSPENDED, JUNE_PROJECTED, MINI)}


def step(index, day, target=N, weight="0.5"):
    return RollStep(step_id=f"S{index}", step_index=index, trade_date=date(2027, 1, day),
                    decision_timestamp=utc(2027, 1, day, 8),
                    eligible_execution_window=IntervalSet(intervals=(TimeInterval(utc(2027, 1, day, 9),
                                                                                  utc(2027, 1, day, 19)),)),
                    previous_weights=(ContractWeight(M, D(1)),), target_weights=(ContractWeight(target, D(1)),),
                    incremental_transfers=(ExposureTransfer(M, target, D(weight)),))


def schedule(*steps, target=N):
    return RollSchedule(schedule_id="BZ-ROLL", strategy_id="two_day", strategy_version="1",
                        outgoing_contracts=(M,), incoming_contracts=(target,), exposure_basis="contract_count",
                        initial_weights=(ContractWeight(M, D(1)),), terminal_weights=(ContractWeight(target, D(1)),),
                        steps=steps or (step(1, 20), step(2, 21)), start_timestamp=utc(2027, 1, 20, 8),
                        end_timestamp=utc(2027, 1, 21, 19), hard_deadline=utc(2027, 1, 22, 19),
                        as_of=utc(2027, 1, 19))


def plan(step_id="S1", position=10, **kw):
    return fr.plan_roll_step(kw.pop("sched", schedule()), step_id, account_id="A1", position_contracts=position,
                             instruments=INSTRUMENTS, as_of=utc(2027, 1, 19, 12), **kw)


class TestPlanning:
    def test_each_step_closes_and_opens_contracts(self) -> None:
        (ins,) = plan().instructions
        assert (ins.close_contracts, ins.open_contracts) == (5, 5)
        assert ins.close_side == "sell" and ins.open_side == "buy" and ins.step_id == "S1"
        assert ins.window_end == utc(2027, 1, 20, 19) and not ins.blocked
        (short,) = plan(position=-10).instructions
        assert short.close_side == "buy" and short.open_side == "sell"
        with pytest.raises(FuturesError, match="not a whole number"):
            plan(position=9)
        assert plan(position=9, rounding_policy="bankers").instructions[0].close_contracts == 4

    def test_quantity_and_exposure_sizing_use_map_roll_exposure(self) -> None:
        sched = schedule(step(1, 20, target=str(MINI.instrument_id), weight="1"), target=str(MINI.instrument_id))
        (ins,) = plan(sched=sched, sizing="quantity").instructions
        assert (ins.close_contracts, ins.open_contracts) == (10, 20)  # 10,000 bbl either way
        assert ins.allocation.residual_exposure == 0
        (exp,) = plan(sizing="exposure", reference_prices={M: "70", N: "80"}, rounding_policy="nearest").instructions
        assert exp.open_contracts == 4  # 5 x 70,000 = 350,000 / 80,000 = 4.375, rounded
        assert exp.allocation.residual_exposure == D(350000) - 4 * 80000
        with pytest.raises(FuturesError, match="reference price"):
            plan(sizing="exposure", reference_prices={M: "70"})

    def test_rolls_into_unavailable_contracts_are_blocked(self) -> None:
        suspended = plan(sched=schedule(step(1, 20, target=str(MAY_SUSPENDED.instrument_id)),
                                        target=str(MAY_SUSPENDED.instrument_id)))
        assert suspended.blocked[0].blocks[0].reason is fr.RollBlockReason.SUSPENDED
        assert suspended.executable == ()
        projected = fr.roll_blocks(JUNE_PROJECTED, on=date(2027, 1, 20))
        assert [b.reason for b in projected] == [fr.RollBlockReason.NOT_LISTED]
        late = fr.roll_blocks(BRENT, on=date(2027, 1, 29))  # its last trading day: the position deadline
        assert fr.RollBlockReason.POSITION_DEADLINE in [b.reason for b in late]
        assert fr.roll_blocks(APRIL, on=date(2027, 1, 20)) == ()


class TestExecution:
    def ledger(self):
        return fp.PositionLedger.with_accounts({"A1": "net"}).record_trade(
            trade(BRENT, "T0", "A1", "buy", 10, "69.50", utc(2027, 1, 10)))

    def test_states_links_and_booking(self) -> None:
        (ins,) = plan().instructions
        execution = fr.RollExecution(instruction=ins)
        assert execution.state(utc(2027, 1, 20, 10)) is fr.RollState.PLANNED
        execution = execution.add(trade(BRENT, "C1", "A1", "sell", 3, "70.20", utc(2027, 1, 20, 10)), "close")
        assert execution.state(utc(2027, 1, 20, 11)) is fr.RollState.PARTIAL and execution.legging == 3
        assert execution.state(utc(2027, 1, 20, 20)) is fr.RollState.MISSED  # window closed unfinished
        execution = (execution.add(trade(BRENT, "C2", "A1", "sell", 2, "70.20", utc(2027, 1, 20, 11)), "close")
                     .add(trade(APRIL, "O1", "A1", "buy", 5, "70.65", utc(2027, 1, 20, 11)), "open"))
        assert execution.state(utc(2027, 1, 21)) is fr.RollState.COMPLETE and execution.legging == 0
        link = fr.roll_link(execution.opening[0])
        assert link["roll_step_id"] == "S1" and link["roll_leg"] == "open" and link["roll_schedule_id"] == "BZ-ROLL"
        with pytest.raises(FuturesError, match="is a buy"):
            execution.add(trade(BRENT, "X", "A1", "buy", 1, "70", utc(2027, 1, 20, 12)), "close")
        with pytest.raises(FuturesError, match="more than"):
            execution.add(trade(APRIL, "O2", "A1", "buy", 1, "70.6", utc(2027, 1, 20, 12)), "open")

        ledger = fr.book_roll(self.ledger(), execution)
        at = utc(2027, 1, 21)
        assert ledger.holding("A1", BRENT, as_of=at).net_contracts == 5
        assert ledger.holding("A1", APRIL, as_of=at).net_contracts == 5
        event = ledger.event(f"{ins.roll_id}:O1")
        assert "step S1" in event.note and "open leg" in event.note
        assert fr.book_roll(ledger, execution) == ledger  # booking again adds nothing

    def test_calendar_tracks_actual_fills(self) -> None:
        sched = schedule()
        (first,) = plan(sched=sched).instructions
        done = fr.RollExecution(instruction=first, closing=(trade(BRENT, "C1", "A1", "sell", 5, "70.2",
                                                                  utc(2027, 1, 20, 10)),),
                                opening=(trade(APRIL, "O1", "A1", "buy", 5, "70.6", utc(2027, 1, 20, 10)),))
        (second,) = plan("S2", sched=sched).instructions
        half = fr.RollExecution(instruction=second, closing=(trade(BRENT, "C2", "A1", "sell", 5, "70.3",
                                                                   utc(2027, 1, 21, 10)),),
                                opening=(trade(APRIL, "O2", "A1", "buy", 2, "70.7", utc(2027, 1, 21, 10)),))
        fills = [fr.step_fill([done], step_id="S1", recorded_at=utc(2027, 1, 20, 12)),
                 fr.step_fill([half], step_id="S2", recorded_at=utc(2027, 1, 21, 12))]
        assert fills[1].filled_fraction == D("0.4")  # the opening leg is behind
        assert [s.step_id for s in get_completed_steps(sched, fills=fills, as_of=utc(2027, 1, 21, 13))] == ["S1"]
        assert get_roll_progress(sched, fills=fills, as_of=utc(2027, 1, 21, 13)) is not None
        assert fr.step_fill([fr.RollExecution(instruction=second)], step_id="S2", recorded_at=utc(2027, 1, 21)) \
            is None


class TestCosts:
    def test_spread_slippage_and_fees_are_separate(self) -> None:
        (ins,) = plan().instructions
        execution = fr.RollExecution(
            instruction=ins, closing=(trade(BRENT, "C1", "A1", "sell", 5, "70.20", utc(2027, 1, 20, 10)),),
            opening=(trade(APRIL, "O1", "A1", "buy", 5, "70.65", utc(2027, 1, 20, 10)),))
        fees = [fr.RollFee(trade_id=t, amount="7.50", currency="USD", kind="exchange", source="fee schedule")
                for t in ("C1", "O1")]
        costs = fr.roll_costs(execution, reference_prices={M: "70.25", N: "70.60"}, fees=fees)
        assert costs.spread_paid_quoted == D("0.45") and costs.spread_paid == D(2250)
        assert costs.slippage == D(500)  # 0.05 worse on each leg x 5,000 bbl
        assert costs.fees == D(15) and costs.execution_cost == D(515)
        partial = fr.roll_costs(execution, reference_prices={M: "70.25"})
        assert partial.slippage is None and partial.missing_references == (N,)
        with pytest.raises(FuturesError, match="not part of roll"):
            fr.roll_costs(execution, fees=[fr.RollFee(trade_id="Z", amount=1, currency="USD", kind="exchange",
                                                      source="x")])

    def test_short_roll_spread_sign(self) -> None:
        (ins,) = plan(position=-10).instructions
        execution = fr.RollExecution(
            instruction=ins, closing=(trade(BRENT, "C1", "A1", "buy", 5, "70.20", utc(2027, 1, 20, 10)),),
            opening=(trade(APRIL, "O1", "A1", "sell", 5, "70.65", utc(2027, 1, 20, 10)),))
        assert fr.roll_costs(execution).spread_paid == D(-2250)  # a short roll in contango earns the spread


def test_quantity_sizing_converts_units_exactly() -> None:
    gallons = listed(fc.cash_settled_product(
        product_id="BZG", specification=spec("BRENT.GAL"), commodity=CommodityReference(commodity_id="BRENT"),
        market_reference=MARKET, economics=fu.ContractEconomics(contract_size=42000, size_unit="gal", currency="USD",
                                                                quotation_unit="USD/gal", tick_size=D("0.0001"))),
        fu.FuturesMaturity.monthly(2027, 4), FTD=date(2026, 1, 5), LTD=date(2027, 2, 26))
    gid = str(gallons.instrument_id)
    sched = schedule(step(1, 20, target=gid, weight="1"), target=gid)
    (ins,) = fr.plan_roll_step(sched, "S1", account_id="A1", position_contracts=10,
                               instruments={**INSTRUMENTS, gid: gallons}, as_of=utc(2027, 1, 19, 12),
                               sizing="quantity").instructions
    assert ins.open_contracts == 10  # 10,000 bbl = 420,000 gal = 10 contracts of 42,000 gal
