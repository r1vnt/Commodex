"""Swap context and protocols (section 18): shared policy and election provider, every provider wired in."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, time
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.contract import MasterAgreementReference
from commodex.instruments.base.observations import MissingDataPolicy
from commodex.instruments.base.parties import PartyReference
from commodex.instruments.base.protocols import ElectionProvider as BaseElectionProvider
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.swaps import protocols
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.collateral.bilateral import bilateral_call
from commodex.instruments.swaps.collateral.cleared import cleared_margin
from commodex.instruments.swaps.collateral.records import CollateralRecord
from commodex.instruments.swaps.collateral.resettable import (
    ResetRecord,
    ResetTerms,
    apply_reset,
)
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.contracts.production_linked import (
    production_linked_swap,
)
from commodex.instruments.swaps.conventions import SwapConventions
from commodex.instruments.swaps.enums import AmountStatus, FeatureKind
from commodex.instruments.swaps.exceptions import SwapValidationError
from commodex.instruments.swaps.exposure.volume import QuantityBasis
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.pricing.disruption import FallbackStep, PublishedFixing
from commodex.instruments.swaps.pricing.futures_based import pin_schedule
from commodex.instruments.swaps.resolution import (
    FeatureElection,
    ResolutionStep,
    SwapResolutionEngine,
    SwapResolutionInputs,
    resolve_swap,
)
from commodex.instruments.swaps.resolution.settlement import generate_outputs
from commodex.instruments.swaps.results.diagnostics import Severity
from commodex.instruments.swaps.settlement.termination import CloseoutAmount
from commodex.instruments.swaps.terms import CollateralTerms, SwapFeature

sys.path.insert(0, str(Path(__file__).parent))
from test_pricing import TestFuturesBased
from test_settlement import BRENT, DATES, MONTHLY, month, swap


def at(m: int, d: int, hour: int = 18) -> datetime:
    return datetime(2027, m, d, hour, tzinfo=UTC)


def ctx(m: int, d: int, **kw) -> SwapContext:
    return SwapContext(as_of=at(m, d), **kw)


def jan(instrument_id: str = "CTX-1", **overrides):
    return swap(instrument_id=instrument_id, termination_date=date(2027, 1, 31), **overrides)


def agent_jan(instrument_id: str):
    """A one-month swap whose conventions name the fixed payer as calculation agent."""
    return jan(instrument_id, conventions=SwapConventions(calculation_agent="fixed_payer"))


def published(days, value="70", received_hour=17):
    return [PublishedFixing(benchmark_id="SYN.DATED", day=d, value=D(value),
                            published_at=datetime.combine(d, time(16), UTC),
                            received_at=datetime.combine(d, time(received_hour), UTC)) for d in days]


class TestProtocols:
    def test_package_types_satisfy_the_structural_interfaces(self) -> None:
        s = jan()
        assert isinstance(s, protocols.SwapInstrumentProtocol)
        leg = s.leg("FLOATING")
        assert isinstance(leg, protocols.SwapLegProtocol)
        assert isinstance(leg.price_rule, protocols.LegPriceRuleProtocol)
        assert isinstance(leg.quantity_rule, protocols.LegQuantityRuleProtocol)
        assert isinstance(SwapResolutionEngine(), protocols.SwapResolver)

    def test_the_election_provider_is_the_shared_one(self) -> None:
        assert protocols.ElectionProvider is BaseElectionProvider
        assert protocols.SwapFixingProvider is protocols.FixingProvider


class TestContext:
    def test_the_shared_missing_data_policy_is_used(self) -> None:
        assert ctx(2, 10).missing_data_policy is MissingDataPolicy.DEFER
        assert ctx(2, 10, missing_data_policy="provisional").missing_data_policy is MissingDataPolicy.PROVISIONAL
        with pytest.raises(SwapValidationError, match="carry_forward"):
            ctx(2, 10, missing_data_policy=MissingDataPolicy.CARRY_FORWARD)
        with pytest.raises(SwapValidationError, match="Unknown missing-data policy"):
            ctx(2, 10, missing_data_policy="guess")

    @pytest.mark.parametrize("name", ["pinned_contract_provider", "volume_provider", "election_provider",
                                      "calculation_agent_provider", "termination_amount_provider",
                                      "collateral_record_provider"])
    def test_every_provider_is_checked_against_its_protocol(self, name: str) -> None:
        with pytest.raises(SwapValidationError, match=name):
            ctx(2, 10, **{name: object()})


class TestPolicies:
    def test_defer_shows_no_estimate_and_provisional_shows_it_as_information(self) -> None:
        q1 = swap(instrument_id="CTX-2")
        inputs = SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1)[:10], D(78))}))
        deferred = resolve_swap(q1, ctx(1, 15), inputs).leg_periods("FLOATING")[0]
        assert deferred.status is AmountStatus.PROVISIONAL
        assert (deferred.provisional_average, deferred.provisional_amount, deferred.gross_amount) == (None, None, None)
        assert deferred.estimate_withheld
        estimated = resolve_swap(q1, ctx(1, 15, missing_data_policy="provisional"), inputs)
        period = estimated.leg_periods("FLOATING")[0]
        assert (period.provisional_average, period.provisional_amount) == (D(78), D(780000))
        assert not period.estimate_withheld
        assert period.gross_amount is None and not estimated.cashflows  # never paid
        assert estimated.policy == "provisional"

    def test_fallback_hands_missing_days_to_the_calculation_agent(self) -> None:
        days = month(1)

        class Agent:
            asked: list = []  # noqa: RUF012 - shared across instances on purpose

            def determinations(self, instrument_id, benchmark_id, days_, *, known_at):
                Agent.asked.append((instrument_id, benchmark_id))
                return {days[0]: D(72)}

        inputs = SwapResolutionInputs(published=published(days[1:]))
        deferred = resolve_swap(agent_jan("CTX-3"), ctx(2, 3, calculation_agent_provider=Agent()), inputs)
        assert deferred.leg_periods("FLOATING")[0].gross_amount is None and Agent.asked == []
        resolved = resolve_swap(agent_jan("CTX-3"), ctx(2, 3, calculation_agent_provider=Agent(),
                                                  missing_data_policy="fallback"), inputs)
        period = resolved.leg_periods("FLOATING")[0]
        (decision,) = period.fallbacks
        assert (decision.day, decision.step, decision.value) == (days[0], FallbackStep.CALCULATION_AGENT, D(72))
        expected = (D(72) + D(70) * (len(days) - 1)) / len(days) * 10000
        assert abs(period.gross_amount - expected) < D("0.01")
        assert Agent.asked == [("CTX-3", "SYN.DATED")]
        assert any(d.code == "policy_fallback" for d in resolved.diagnostics)
        assert decision.decided_by == "fixed_payer"

    def test_fallback_needs_a_named_calculation_agent(self) -> None:
        days = month(1)

        class Agent:
            def determinations(self, *a, known_at):
                raise AssertionError("not asked: the conventions name no calculation agent")

        resolved = resolve_swap(jan("CTX-3B"), ctx(2, 3, calculation_agent_provider=Agent(),
                                                   missing_data_policy="fallback"),
                                SwapResolutionInputs(published=published(days[1:])))
        assert resolved.leg_periods("FLOATING")[0].gross_amount is None
        assert any(d.code == "no_calculation_agent" for d in resolved.diagnostics)

    def test_supplied_agent_determinations_take_priority(self) -> None:
        days = month(1)

        class Agent:
            def determinations(self, *a, known_at):
                raise AssertionError("not asked: determinations were supplied")

        inputs = SwapResolutionInputs(published=published(days[1:]),
                                      agent_determinations={"SYN.DATED": {days[0]: "70"}})
        resolved = resolve_swap(agent_jan("CTX-4"), ctx(2, 3, calculation_agent_provider=Agent(),
                                                  missing_data_policy="fallback"), inputs)
        assert resolved.leg_periods("FLOATING")[0].gross_amount == D(700000)


class TestProviders:
    def test_fixings_received_after_the_cutoff_are_dropped(self) -> None:
        days = month(1)

        class Fixings:
            def published_fixings(self, benchmark_id, start, end, *, known_at):
                # A badly behaved provider: the last day arrives after the cutoff.
                return published(days[:-1]) + [PublishedFixing(
                    benchmark_id="SYN.DATED", day=days[-1], value=D(70), published_at=at(2, 1, 16),
                    received_at=at(2, 9))]

        resolved = resolve_swap(jan("CTX-5"), ctx(2, 3, fixing_provider=Fixings()))
        period = resolved.leg_periods("FLOATING")[0]
        assert period.gross_amount is None and days[-1] in period.missing_fixings["SYN.DATED"]

    def test_pinned_contracts_come_from_the_provider(self) -> None:
        s = jan("CTX-6")
        period = s.periods("FLOATING")[0]
        schedule = pin_schedule(TestFuturesBased().rule(), date(2027, 1, 1), date(2027, 1, 31),
                                (TestFuturesBased.FEB, TestFuturesBased.MAR, TestFuturesBased.APR))

        class Pins:
            def pinned_schedule(self, instrument_id, leg_id, period_id, start, end, *, known_at):
                return schedule if leg_id == "FLOATING" else None

        seen = []
        engine = SwapResolutionEngine().with_step(ResolutionStep(
            "outputs", lambda state: seen.append(dict(state.schedules.pinned)) or generate_outputs(state),
            ("amounts", "netting", "features")))
        engine.resolve(s, ctx(1, 8, pinned_contract_provider=Pins()),
                       SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1)[:5], D(70))}),
                                            perspective="fixed_payer"))
        assert seen == [{("FLOATING", str(period.period_id)): schedule}]

    def test_reported_volume_comes_from_the_volume_provider(self) -> None:
        output = production_linked_swap(
            instrument_id="CTX-7", **DATES, termination_date=date(2027, 1, 31), commodity=BRENT,
            benchmark=BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl"), fixed_price="70",
            currency="USD", schedule=MONTHLY, production_key="FIELD-1", unit="bbl", share="0.5")

        class Volumes:
            def volume(self, production_key, start, end, *, known_at):
                return D(20000) if production_key == "FIELD-1" else None

        resolved = resolve_swap(output, ctx(2, 3, volume_provider=Volumes()),
                                SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(
                                    month(1), D(78))})))
        period = resolved.leg_periods("FLOATING")[0]
        assert (period.quantity, period.quantity_basis) == (D(10000), QuantityBasis.ACTUAL)

    def test_elections_come_from_the_shared_election_provider(self) -> None:
        feature = SwapFeature(feature_id="EXT-1", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                              terms={"extension_date": date(2027, 3, 15), "extended_termination": date(2027, 6, 30)})
        extendible = swap(instrument_id="CTX-8", features=(feature,))

        class Elections:
            def get_elections(self, instrument, *, context):
                return [FeatureElection(feature_id="EXT-1", decided_by="fixed_payer", made_at=at(2, 9),
                                        decision="extend"),
                        FeatureElection(feature_id="EXT-1", decided_by="fixed_payer", made_at=at(3, 1),
                                        decision="later")]  # after the cutoff: ignored

        resolved = resolve_swap(extendible, ctx(2, 10, election_provider=Elections()))
        assert [e[1] for e in resolved.lifecycle_events if e[1].startswith("election")] == ["election:extend"]

    def test_termination_amount_becomes_a_closeout_cash_flow(self) -> None:
        s = jan("CTX-9")
        trade = SwapTrade(trade_id="T-CTX-9", instrument=s, executed_at=datetime(2026, 12, 15, 15, tzinfo=UTC),
                          parties={"floating_payer": PartyReference(party_id="SYN.PRODUCER"),
                                   "fixed_payer": PartyReference(party_id="SYN.BANK")})
        amount = CloseoutAmount(payer="floating_payer", receiver="fixed_payer", amount="125000", currency="USD",
                                payment_date=date(2027, 1, 20), source="agreed")

        class Termination:
            def termination_amount(self, instrument_id, *, known_at):
                return amount

        terminated = SwapResolutionInputs(trade=trade, terminated_on=date(2027, 1, 15))
        missing = resolve_swap(s, ctx(1, 16), terminated)
        assert any(d.code == "termination_amount_missing" and d.severity is Severity.UNRESOLVED
                   for d in missing.diagnostics)
        paid = resolve_swap(s, ctx(1, 16, termination_amount_provider=Termination()), terminated)
        (flow,) = [c for c in paid.cashflows if "TERMINATION" in str(getattr(c, "cashflow_id", ""))]
        assert flow.amount.value == D(125000)

    def test_without_a_trade_the_closeout_names_the_roles(self) -> None:
        amount = CloseoutAmount(payer="floating_payer", receiver="fixed_payer", amount="125000", currency="USD",
                                payment_date=date(2027, 1, 20), source="agreed")
        resolved = resolve_swap(jan("CTX-9B"), ctx(1, 16), SwapResolutionInputs(terminated_on=date(2027, 1, 15),
                                                                               termination_amount=amount))
        (flow,) = [c for c in resolved.cashflows if "TERMINATION" in c.cashflow_id]
        assert flow.amount.value == D(125000)
        assert any(d.code == "parties_are_roles" and d.severity is Severity.WARNING for d in resolved.diagnostics)


def record(kind, amount, held_by, *, as_of=date(2027, 2, 2), received=None, **kw):
    return CollateralRecord(record_id=f"{kind}-{amount}-{held_by}", kind=kind, amount=amount, currency="USD",
                            as_of=as_of, received_at=received or at(2, 2, 20), source="SYN.PLATFORM", held_by=held_by, **kw)


def csa_jan(instrument_id: str, **terms):
    return jan(instrument_id, collateral_terms=CollateralTerms(
        currency="USD", agreement=MasterAgreementReference(agreement_id="SYN.CSA.1"), **terms))


class TestCollateral:
    def test_records_are_typed_checked_and_cut_off(self) -> None:
        early = record("balance", "250000", "fixed_payer", agreement_id="SYN.CSA.1")
        late = record("balance", "300000", "fixed_payer", received=at(2, 9), agreement_id="SYN.CSA.1")

        class Collateral:
            def collateral_records(self, instrument_id, *, known_at):
                return [late, early]

        resolved = resolve_swap(jan("CTX-10"), ctx(2, 3, collateral_record_provider=Collateral()))
        assert resolved.collateral_records == (early,)
        assert any(d.code == "collateral_after_cutoff" for d in resolved.diagnostics)
        with pytest.raises(SwapValidationError, match="CollateralRecord"):
            resolve_swap(jan("CTX-10"), ctx(2, 3), SwapResolutionInputs(collateral_records=[{"balance": 1}]))
        before = record("balance", "1", "fixed_payer", as_of=date(2026, 11, 15), agreement_id="SYN.CSA.1")
        ignored = resolve_swap(jan("CTX-10"), ctx(2, 3), SwapResolutionInputs(collateral_records=[before, early]))
        assert ignored.collateral_records == (early,)
        assert any(d.code == "collateral_before_trade" for d in ignored.diagnostics)
        with pytest.raises(SwapValidationError, match="held_by"):
            record("exposure", "1", None)

    def test_bilateral_call_applies_threshold_minimum_transfer_and_rounding(self) -> None:
        s = csa_jan("CTX-11", threshold="100000", minimum_transfer="50000", rounding="10000")
        exposure = record("exposure", "432100", "fixed_payer", agreement_id="SYN.CSA.1")
        held = record("balance", "150000", "fixed_payer", agreement_id="SYN.CSA.1")
        resolved = resolve_swap(s, ctx(2, 3), SwapResolutionInputs(collateral_records=[exposure, held]))
        call = resolved.collateral_call
        # Required 332,100; held 150,000; deliver 182,100, rounded up to 190,000.
        assert (call.required, call.held, call.unrounded, call.amount) == (D(332100), D(150000), D(182100),
                                                                         D(190000))
        assert (call.deliverer.value, call.receiver.value, call.kind) == ("floating_payer", "fixed_payer", "delivery")
        small = bilateral_call(s.collateral_terms, record("exposure", "280000", "fixed_payer"),
                               held, roles=s.roles)
        assert small.amount == 0 and small.below_minimum_transfer  # 30,000 is below the 50,000 minimum
        back = bilateral_call(s.collateral_terms, record("exposure", "120000", "fixed_payer"), held, roles=s.roles)
        # Required 20,000 against 150,000 held: return 130,000, rounded down.
        assert (back.amount, back.deliverer.value, back.kind) == (D(130000), "fixed_payer", "return")
        assert (call.returned, call.delivered) == (D(0), D(190000))
        # The other side holds 60,000 of the fixed payer's collateral and now owes it 232,100 of cover.
        other = record("balance", "60000", "floating_payer")
        swing = bilateral_call(s.collateral_terms, exposure, other, roles=s.roles)
        assert (swing.kind, swing.returned, swing.delivered, swing.amount) == ("return_and_delivery", D(60000),
                                                                               D(340000), D(400000))

    def test_cleared_margin_reports_shortfall_per_margin_type(self) -> None:
        im_req = record("requirement", "600000", "fixed_payer", clearing_house="SYN.CCP", margin_type="initial_margin")
        im_bal = record("balance", "550000", "floating_payer", clearing_house="SYN.CCP",
                        margin_type="initial_margin")
        (line,) = cleared_margin([im_req, im_bal], poster="fixed_payer")
        assert (line.required, line.posted, line.shortfall) == (D(600000), D(550000), D(50000))
        resolved = resolve_swap(jan("CTX-12"), ctx(2, 3), SwapResolutionInputs(
            collateral_records=[im_req, im_bal], perspective="fixed_payer"))
        assert resolved.cleared_margin == (line,)
        unnamed = resolve_swap(jan("CTX-12"), ctx(2, 3), SwapResolutionInputs(collateral_records=[im_req, im_bal]))
        assert unnamed.cleared_margin == (line,)  # the side comes from the requirement

    def test_reset_pays_only_when_triggered(self) -> None:
        terms = ResetTerms(reset_dates=(date(2027, 3, 31), date(2027, 6, 30)), currency="USD", threshold="50000",
                           payment_lag_days=2)
        big = ResetRecord(reset_date=date(2027, 3, 31), amount="80000", payer="fixed_payer",
                          receiver="floating_payer", currency="USD", new_fixed_price="74", source="SYN.AGENT",
                          received_at=at(3, 31))
        outcome = apply_reset(terms, big)
        assert (outcome.triggered, outcome.payment_date, outcome.new_fixed_price) == (True, date(2027, 4, 2), D(74))
        small = apply_reset(terms, ResetRecord(reset_date=date(2027, 6, 30), amount="20000", payer="fixed_payer",
                                               receiver="floating_payer", currency="USD", new_fixed_price=None,
                                               source="SYN.AGENT", received_at=at(6, 30)))
        assert (small.triggered, small.payment_date, small.new_fixed_price) == (False, None, None)
        with pytest.raises(SwapValidationError, match="not an agreed reset date"):
            apply_reset(terms, ResetRecord(reset_date=date(2027, 5, 31), amount="1", payer="fixed_payer",
                                           receiver="floating_payer", currency="USD", new_fixed_price="70",
                                           source="SYN.AGENT", received_at=at(5, 31)))
