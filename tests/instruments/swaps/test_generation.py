"""Public swaps interface (section 19): observables, schedule, lifecycle and payoffs on the swap; money on the trade."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.parties import PartyReference
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.payoffs.context import create_realised_context
from commodex.instruments.payoffs.enums import EvaluationStatus
from commodex.instruments.payoffs.linear import FixedFloatingSwapPayoff
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.enums import CommonPricing, ContractState, FeatureKind
from commodex.instruments.swaps.exceptions import SwapValidationError
from commodex.instruments.swaps.generation import observations
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.lifecycle.amendments import (
    SwapVersionHistory,
    amend_price,
)
from commodex.instruments.swaps.requirements import RequirementKind
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.settlement.determination import determine_periods
from commodex.instruments.swaps.terms import SwapFeature

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import BRENT, DATES, MONTHLY, eur_floating_swap, month, swap

PRODUCER, BANK = PartyReference(party_id="SYN.PRODUCER"), PartyReference(party_id="SYN.BANK")


def at(m: int, d: int, hour: int = 18) -> datetime:
    return datetime(2027, m, d, hour, tzinfo=UTC)


def ctx(m: int, d: int, **kw) -> SwapContext:
    return SwapContext(as_of=at(m, d), **kw)


def trade_of(s, trade_id="T-GEN") -> SwapTrade:
    return SwapTrade(trade_id=trade_id, instrument=s, executed_at=datetime(2026, 12, 15, 15, tzinfo=UTC),
                     parties={"floating_payer": PRODUCER, "fixed_payer": BANK})


def market(days, value="78") -> SwapResolutionInputs:
    return SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(days, D(value))}))


class TestSwapInterface:
    def test_required_observables_mark_what_is_met_and_what_is_missing(self) -> None:
        q1 = swap(instrument_id="GEN-1")
        needs = q1.required_observables(ctx(2, 16), market(month(1) + month(2)[:12]))
        fixings = [n for n in needs if n.kind is RequirementKind.FIXING]
        assert [n.met for n in fixings] == [True, False, False]
        assert len(fixings[1].missing_days) == 8 and fixings[0].missing_days == ()
        unmet = q1.required_inputs(ctx(2, 16), market(month(1) + month(2)[:12]))
        assert {(r.kind, r.key) for r in unmet} == {(RequirementKind.FIXING, "SYN.DATED")}

    def test_schedule_keeps_each_leg_and_reports_shared_payment_dates(self) -> None:
        q1 = swap(instrument_id="GEN-2")
        schedule = q1.generate_schedule(ctx(1, 5))
        assert set(schedule.periods) == {"FIXED", "FLOATING"} and len(schedule.periods["FLOATING"]) == 3
        assert len(schedule.payment_groups) == 3 and schedule.version == 1
        assert len(schedule.payment_dates) == 3

    def test_lifecycle_shows_states_occurred_and_upcoming_events(self) -> None:
        q1 = swap(instrument_id="GEN-3")
        history = SwapVersionHistory.start(q1, recorded_at=at(1, 1))
        amended = amend_price(history, determine_periods(q1, None, as_of=date(2027, 2, 10)), leg_id="FIXED",
                              new_price="75", effective_date=date(2027, 3, 1), recorded_at=at(2, 10),
                              amendment_id="PX-1")
        view = q1.generate_lifecycle(ctx(2, 16), SwapResolutionInputs(history=amended,
                                                                      market=market(month(1)).market))
        assert view.contract_state is ContractState.ACTIVE and view.version == 2
        assert [e[2] for e in view.occurred] == ["original", "PX-1"]
        assert view.next_event.on > date(2027, 2, 16)
        assert [e.on for e in view.upcoming] == sorted(e.on for e in view.upcoming)

    def test_fixed_floating_payoff_reproduces_the_leg_engine(self) -> None:
        q1 = swap(instrument_id="GEN-4")
        (definition,) = q1.generate_payoffs(ctx(1, 5))
        assert isinstance(definition.payoff, FixedFloatingSwapPayoff) and definition.perspective == "fixed_payer"
        prices = {1: "78", 2: "66", 3: "71"}
        fixings = {d: D(prices[m]) for m in (1, 2, 3) for d in month(m)}
        resolved = resolve_swap(q1, ctx(4, 10), SwapResolutionInputs(
            market=LegInputs(fixings={"SYN.DATED": fixings}), perspective="fixed_payer"))
        values = observations(resolved, definition)
        context = create_realised_context(effective_at=at(4, 10), knowledge_time=at(4, 10),
                                          realised_observations=values)
        result = definition.payoff.evaluate(context)
        assert result.status is EvaluationStatus.COMPLETE
        # The spec's example: +80,000, -40,000, +10,000 to the floating receiver.
        assert [r.value for r in result.component_results] == [D(80000), D(-40000), D(10000)]
        # Each period agrees with the leg engine's gross amounts, and so does the total.
        legs = zip(resolved.leg_periods("FLOATING"), resolved.leg_periods("FIXED"), strict=True)
        assert [f.gross_amount - x.gross_amount for f, x in legs] == [r.value for r in result.component_results]
        assert result.value == D(50000)

    def test_shapes_without_a_shared_payoff_say_so(self) -> None:
        (quanto,) = eur_floating_swap().generate_payoffs(ctx(1, 5))
        assert quanto.payoff is None and "different currencies" in quanto.note and "leg engine" in quanto.note
        feature = SwapFeature(feature_id="CAP-1", kind=FeatureKind.BOUNDED, holder="fixed_payer",
                              terms={"cap": "90"})
        (capped,) = swap(instrument_id="GEN-5", features=(feature,)).generate_payoffs(ctx(1, 5))
        assert capped.payoff is None and "CAP-1" in capped.note

    def test_a_swap_alone_has_no_cash_flows(self) -> None:
        q1 = swap(instrument_id="GEN-6")
        assert not hasattr(q1, "generate_cashflows")


class TestTradeInterface:
    def test_cash_flows_and_obligations_name_the_trade_parties(self) -> None:
        jan = swap(instrument_id="GEN-7", termination_date=date(2027, 1, 31))
        trade = trade_of(jan)
        (flow,) = trade.generate_cashflows(ctx(2, 10), market(month(1)))
        assert flow.payer == PRODUCER and flow.receiver == BANK  # 780,000 against 700,000: the producer pays
        (obligation,) = trade.generate_obligations(ctx(2, 10), market(month(1)))
        assert obligation.amount == D(80000)
        assert resolve_swap(trade, ctx(2, 10), market(month(1))).cashflows == (flow,)

    def test_exposures_need_a_side_given_as_a_role_or_party(self) -> None:
        jan = swap(instrument_id="GEN-8", termination_date=date(2027, 1, 31))
        trade = trade_of(jan)
        with pytest.raises(SwapValidationError, match="perspective"):
            trade.generate_exposures(ctx(1, 15), market(month(1)[:10]))
        by_party = trade.generate_exposures(ctx(1, 15), market(month(1)[:10]), perspective="SYN.BANK")
        by_role = trade.generate_exposures(ctx(1, 15), market(month(1)[:10]), perspective="fixed_payer")
        assert by_party == by_role and by_party
        with pytest.raises(SwapValidationError, match="neither a party"):
            trade.generate_exposures(ctx(1, 15), perspective="SYN.STRANGER")

    def test_generate_all_comes_from_one_resolution(self) -> None:
        jan = swap(instrument_id="GEN-9", termination_date=date(2027, 1, 31))
        trade = trade_of(jan)
        outputs = trade.generate_all(ctx(2, 10), market(month(1)), perspective=BANK)
        assert outputs.cashflows == trade.generate_cashflows(ctx(2, 10), market(month(1)))
        assert outputs.obligations and outputs.exposures and outputs.resolved.perspective == "fixed_payer"


class TestWiderPayoffs:
    def evaluate(self, swap_, definition, prices):
        fixings = {"SYN.DATED": {d: D(prices[m]) for m in prices for d in month(m)}}
        resolved = resolve_swap(swap_, ctx(4, 10), SwapResolutionInputs(market=LegInputs(fixings=fixings)))
        values = observations(resolved, definition)
        context = create_realised_context(effective_at=at(4, 10), knowledge_time=at(4, 10),
                                          realised_observations=values)
        return resolved, definition.payoff.evaluate(context)

    def test_floating_multiplier_and_differential_map_exactly(self) -> None:
        q1 = swap(instrument_id="GEN-10", multiplier="2", differential="1.5")
        (definition,) = q1.generate_payoffs(ctx(1, 5))
        assert isinstance(definition.payoff, FixedFloatingSwapPayoff)
        (first, *_) = definition.payoff.periods
        assert (first.quantity, first.fixed_price) == (D(20000), D("34.25"))  # (70 - 1.5) / 2
        resolved, result = self.evaluate(q1, definition, {1: "78", 2: "66", 3: "71"})
        engine = [f.gross_amount - x.gross_amount for f, x in
                  zip(resolved.leg_periods("FLOATING"), resolved.leg_periods("FIXED"), strict=True)]
        assert [r.value for r in result.component_results] == engine

    def test_an_inexact_multiplier_has_no_shared_payoff(self) -> None:
        q1 = swap(instrument_id="GEN-11", multiplier="3")
        (definition,) = q1.generate_payoffs(ctx(1, 5))
        assert definition.payoff is None and "not exact" in definition.note

    def test_basis_swap_maps_to_the_floating_floating_payoff(self) -> None:
        hub = BenchmarkReference(benchmark_id="SYN.HUB", currency="USD", unit="bbl")
        basis = basis_swap(instrument_id="GEN-12", **DATES, termination_date=date(2027, 2, 28), commodity=BRENT,
                           first_benchmark=BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl"),
                           second_benchmark=hub, currency="USD", schedule=MONTHLY, quantity="10000", unit="bbl",
                           spread="2", common_pricing=CommonPricing.APPLIES)
        (definition,) = basis.generate_payoffs(ctx(1, 5))
        assert definition.payoff is not None and definition.payoff.periods[0].fixed_price == D(-2)
        fixings = {"SYN.DATED": {d: D(78) for d in month(1) + month(2)},
                   "SYN.HUB": {d: D(75) for d in month(1) + month(2)}}
        resolved = resolve_swap(basis, ctx(3, 10), SwapResolutionInputs(market=LegInputs(fixings=fixings)))
        context = create_realised_context(effective_at=at(3, 10), knowledge_time=at(3, 10),
                                          realised_observations=observations(resolved, definition))
        result = definition.payoff.evaluate(context)
        first_leg, second_leg = (leg.leg_id for leg in basis.legs)
        engine = [a.gross_amount - b.gross_amount for a, b in
                  zip(resolved.leg_periods(first_leg), resolved.leg_periods(second_leg), strict=True)]
        assert [r.value for r in result.component_results] == engine == [D(50000), D(50000)]  # (78 + 2 - 75) x 10k
