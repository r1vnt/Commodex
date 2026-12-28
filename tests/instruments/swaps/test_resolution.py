"""Swap resolution engine (section 17): named steps, supplied inputs over providers, cutoff-true results."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, time
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.core.conventions.settlement.netting import NettingGroupResult
from commodex.core.conventions.settlement.types import CashObligation
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.enums import (
    AmountStatus,
    ContractState,
    FeatureKind,
    PeriodDeterminationState,
)
from commodex.instruments.swaps.exceptions import (
    SwapResolutionError,
    SwapValidationError,
)
from commodex.instruments.swaps.exposure import outstanding_exposure
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.lifecycle.amendments import (
    SwapVersionHistory,
    amend_price,
)
from commodex.instruments.swaps.pricing.disruption import (
    FallbackStep,
    FallbackTerms,
    PublishedFixing,
)
from commodex.instruments.swaps.requirements import RequirementKind
from commodex.instruments.swaps.resolution import (
    FeatureElection,
    ResolutionStep,
    SwapResolutionEngine,
    SwapResolutionInputs,
    resolve_swap,
)
from commodex.instruments.swaps.results import ComponentStatus
from commodex.instruments.swaps.settlement.determination import determine_periods
from commodex.instruments.swaps.terms import SwapFeature

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import month, swap

JAN_FEB = month(1) + month(2)


def at(m: int, d: int, hour: int = 18) -> datetime:
    return datetime(2027, m, d, hour, tzinfo=UTC)


def ctx(m: int, d: int, **kw) -> SwapContext:
    return SwapContext(as_of=at(m, d), **kw)


def prices(days, value="78") -> LegInputs:
    return LegInputs(fixings={"SYN.DATED": dict.fromkeys(days, D(value))})


class TestEngine:
    def test_mid_life_resolution_keeps_each_period_and_component_apart(self) -> None:
        q1 = swap(instrument_id="RES-1")
        known = month(1) + month(2)[:12]
        resolved = resolve_swap(q1, ctx(2, 16, missing_data_policy="provisional"),
                                SwapResolutionInputs(market=prices(known), perspective="fixed_payer"))
        assert resolved.components["schedules"] is ComponentStatus.RESOLVED
        assert resolved.components["quantities"] is ComponentStatus.RESOLVED
        assert resolved.components["amounts"] is ComponentStatus.PARTIAL
        jan = resolved.leg_periods("FLOATING")[0]
        assert (jan.gross_amount, jan.average, jan.determination_state) == (D(780000), D(78),
                                                                            PeriodDeterminationState.DETERMINED)
        feb = resolved.leg_periods("FLOATING")[1]
        assert feb.gross_amount is None and feb.provisional_average == D(78)
        assert len(feb.known_fixings["SYN.DATED"]) == 12 and len(feb.missing_fixings["SYN.DATED"]) == 8
        assert resolved.contract_state is ContractState.ACTIVE
        # January's group pays 80,000 net; February's makes no payment.
        assert all(isinstance(g, NettingGroupResult) for g in resolved.netting_groups)
        (payable,) = resolved.payable_groups
        (obligation,) = payable.output_obligations
        assert isinstance(obligation, CashObligation) and obligation.amount == D(80000)
        assert len(resolved.cashflows) == 1
        unpaid_feb = [g for g in resolved.netting_groups if not g.output_obligations]
        assert unpaid_feb and all(g.ineligibility_reasons for g in unpaid_feb)
        assert {r.key for r in resolved.unresolved_requirements} == {"SYN.DATED"}
        assert resolved.exposures  # exposures from the holder's side

    def test_fixings_dated_after_the_evaluated_day_are_not_used(self) -> None:
        q1 = swap(instrument_id="RES-2")
        resolved = resolve_swap(q1, ctx(1, 15), SwapResolutionInputs(market=prices(JAN_FEB)))
        jan = resolved.leg_periods("FLOATING")[0]
        assert jan.status is AmountStatus.PROVISIONAL and max(jan.known_fixings["SYN.DATED"]) <= date(2027, 1, 15)

    def test_an_earlier_cutoff_uses_the_version_in_force_then(self) -> None:
        q1 = swap(instrument_id="RES-3")
        history = SwapVersionHistory.start(q1, recorded_at=at(1, 1))
        statuses = determine_periods(q1, None, as_of=date(2027, 2, 10))
        amended = amend_price(history, statuses, leg_id="FIXED", new_price="75", effective_date=date(2027, 3, 1),
                              recorded_at=at(2, 10), amendment_id="PX-1")
        before = resolve_swap(amended, ctx(2, 5))
        after = resolve_swap(amended, ctx(2, 20))
        assert (before.source_version, after.source_version) == (1, 2)
        assert before.leg_periods("FIXED")[2].gross_amount == D(700000)
        assert after.leg_periods("FIXED")[2].gross_amount == D(750000)
        assert [e[2] for e in after.lifecycle_events] == ["original", "PX-1"]

    def test_fallback_decisions_are_kept_on_the_period(self) -> None:
        jan = swap(instrument_id="RES-4", termination_date=date(2027, 1, 31))
        days = month(1)
        published = [PublishedFixing(benchmark_id="SYN.DATED", day=d, value=D(70),
                                     published_at=datetime.combine(d, time(16), UTC),
                                     received_at=datetime.combine(d, time(17), UTC)) for d in days[1:]]
        published.append(PublishedFixing(benchmark_id="SYN.WTI", day=days[0], value=D(66),
                                         published_at=datetime.combine(days[0], time(16), UTC),
                                         received_at=datetime.combine(days[0], time(17), UTC)))
        terms = FallbackTerms(sequence=("alternate_benchmark",), alternates={"SYN.DATED": ("SYN.WTI", "4")})
        resolved = resolve_swap(jan, ctx(2, 3), SwapResolutionInputs(published=published,
                                                                     fallback_terms={"SYN.DATED": terms}))
        period = resolved.leg_periods("FLOATING")[0]
        (fallback,) = period.fallbacks
        assert (fallback.day, fallback.step, fallback.value) == (days[0], FallbackStep.ALTERNATE_BENCHMARK, D(70))
        assert period.gross_amount == D(700000)


class TestInputsAndProviders:
    def test_supplied_records_take_priority_over_providers(self) -> None:
        class Payments:
            calls = 0

            def payments(self, instrument_id, *, known_at):
                Payments.calls += 1
                return ()

        jan = swap(instrument_id="RES-5", termination_date=date(2027, 1, 31))
        context = ctx(2, 10, payment_provider=Payments())
        resolve_swap(jan, context, SwapResolutionInputs(market=prices(month(1))))
        assert Payments.calls == 1
        from commodex.instruments.swaps.settlement.determination import PaymentRecord
        paid = [PaymentRecord(payment_id="P", leg_id="FLOATING", period_id=jan.periods("FLOATING")[0].period_id,
                              amount=D(780000), currency="USD", paid_on=date(2027, 2, 5))]
        resolved = resolve_swap(jan, context, SwapResolutionInputs(market=prices(month(1)), payments=paid))
        assert Payments.calls == 1  # not asked: payments were supplied
        assert resolved.leg_periods("FLOATING")[0].paid == D(780000)

    def test_providers_must_satisfy_their_protocol(self) -> None:
        with pytest.raises(SwapValidationError, match="FixingProvider"):
            ctx(2, 10, fixing_provider=object())

    def test_elections_meet_election_requirements(self) -> None:
        feature = SwapFeature(feature_id="EXT-1", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                              terms={"extension_date": date(2027, 3, 15), "extended_termination": date(2027, 6, 30)})
        extendible = swap(instrument_id="RES-6", features=(feature,))
        waiting = resolve_swap(extendible, ctx(2, 10))
        assert RequirementKind.ELECTION in {r.kind for r in waiting.unresolved_requirements}
        assert waiting.components["elections"] is ComponentStatus.PARTIAL
        elected = resolve_swap(extendible, ctx(2, 10), SwapResolutionInputs(elections=[
            FeatureElection(feature_id="EXT-1", decided_by="fixed_payer", made_at=at(2, 9), decision="extend")]))
        assert RequirementKind.ELECTION not in {r.kind for r in elected.unresolved_requirements}
        assert any(e[1] == "election:extend" for e in elected.lifecycle_events)

    def test_fail_policy_raises_on_due_requirements(self) -> None:
        jan = swap(instrument_id="RES-7", termination_date=date(2027, 1, 31))
        with pytest.raises(SwapResolutionError, match="SYN.DATED"):
            resolve_swap(jan, ctx(2, 10, missing_data_policy="fail"))


class TestSteps:
    def test_steps_can_be_replaced_and_order_is_checked(self) -> None:
        engine = SwapResolutionEngine()
        assert engine.step_names == ("terms", "elections", "schedules", "quantities", "features", "pricing", "amounts",
                                     "netting", "outputs")
        seen = []
        custom = engine.with_step(ResolutionStep("netting", lambda state: seen.append("custom") or
                                                 engine_netting(state), ("amounts",)))
        custom.resolve(swap(instrument_id="RES-8", termination_date=date(2027, 1, 31)), ctx(2, 10))
        assert seen == ["custom"]
        with pytest.raises(SwapValidationError, match="cycle"):
            SwapResolutionEngine((ResolutionStep("a", lambda s: None, ("b",)),
                                  ResolutionStep("b", lambda s: None, ("a",))))


def engine_netting(state):
    from commodex.instruments.swaps.resolution.settlement import resolve_netting
    return resolve_netting(state)


class TestNetCredit:
    def test_credit_is_reported_per_leg_and_after_agreed_netting(self) -> None:
        jan = swap(instrument_id="RES-9", termination_date=date(2027, 1, 31))
        result = outstanding_exposure(jan, as_of=date(2027, 2, 3), perspective="fixed_payer",
                                      inputs=prices(month(1)))
        assert [c.amount for c in result.credit] == [D(780000)]  # the floating leg, before netting
        (net,) = result.net_credit
        assert (net.amount, net.netted, net.counterparty) == (D(80000), True, "floating_payer")
        assert len(net.lines) == 2
        owed_by_us = outstanding_exposure(jan, as_of=date(2027, 2, 3), perspective="fixed_payer",
                                          inputs=prices(month(1), "66"))
        assert owed_by_us.net_credit == ()  # 660,000 against 700,000: the holder owes, so no credit
