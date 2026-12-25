"""Section 19: the public futures interface."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures.enums import ListingStatus
from commodex.instruments.futures.exposure import ExposureKind
from commodex.instruments.futures.resolution import (
    FuturesResolutionInputs,
    resolve_future,
)
from commodex.instruments.observables.types import CommodityReference

from .test_expiry import (
    BRENT,
    CCP,
    HOLDER,
    MARKET,
    listed,
    session,
    settle,
    spec,
    trade,
    utc,
)
from .test_resolution import PRICES, brent_ledger, ctx

SESSIONS = [session(27), session(28), session(29, True)]


def inputs(ledger=None, **kw):
    return FuturesResolutionInputs(holder=HOLDER, clearing_house=CCP, ledger=ledger or brent_ledger(), prices=PRICES,
                                   sessions=SESSIONS, **kw)


def holding_at(when, account="A1"):
    return brent_ledger().holding(account, BRENT, when)


class TestContractInterface:
    def test_lifecycle_needs_no_holding(self) -> None:
        view = BRENT.generate_lifecycle(ctx(utc(2027, 1, 28, 21)))
        assert view.listing_status is ListingStatus.TRADING
        assert [e.event_type.value for e in view.occurred] == ["FTD"]
        assert view.next_event.event_type.value in ("LTD", "FSD") and view.next_event.value == date(2027, 1, 29)

    def test_required_observables_and_inputs(self) -> None:
        needs = BRENT.required_observables(ctx(utc(2027, 1, 28, 22)), inputs())
        by_kind = {n.kind: n for n in needs}
        assert by_kind["daily_settlement"].met and not by_kind["final_price"].met
        assert by_kind["final_price"].on == date(2027, 1, 29)
        unmet = {r.requirement_id.rsplit(":", 1)[-1] for r in BRENT.required_inputs(ctx(utc(2027, 1, 28, 22)))}
        assert "final_price" in unmet

    def test_a_contract_alone_cannot_owe_money(self) -> None:
        assert not hasattr(BRENT, "generate_cashflows") and not hasattr(BRENT, "generate_payoff")
        assert BRENT.resolve(ctx(utc(2027, 1, 28, 22)), FuturesResolutionInputs(prices=PRICES)).holding is None


class TestHoldingInterface:
    def test_settlements_cashflows_and_exposures_come_from_the_holding(self) -> None:
        holding = holding_at(utc(2027, 1, 28, 22))
        context = ctx(utc(2027, 1, 28, 22))
        chain = holding.generate_settlements(context, inputs())
        assert [p.variation for p in chain.chain.periods] == [D(5000), D(-7000)]
        flows = holding.generate_cashflows(context, inputs())
        assert [f.signed_amount for f in flows] == [D(5000), D(-7000)]
        assert flows == resolve_future(BRENT, context, inputs(account_id="A1")).cashflows
        (exposure,) = holding.generate_exposures(context, inputs())
        assert exposure.kind is ExposureKind.POSITION and exposure.quantity == D(10000)
        assert holding.generate_obligations(context, inputs()) == ()

    def test_the_holding_must_match_its_ledger(self) -> None:
        bogus = fu.FuturesHolding(holding_id="H", account_id="A1", instrument=BRENT, as_of=utc(2027, 1, 28, 22),
                                  long_contracts=3)
        with pytest.raises(fu.FuturesValidationError, match="does not match the ledger"):
            bogus.generate_cashflows(ctx(utc(2027, 1, 28, 22)), inputs())
        with pytest.raises(fu.FuturesValidationError, match="position ledger"):
            holding_at(utc(2027, 1, 28, 22)).generate_cashflows(ctx(utc(2027, 1, 28, 22)),
                                                                FuturesResolutionInputs(prices=PRICES))
        with pytest.raises(fu.FuturesValidationError, match="after the knowledge cutoff"):
            holding_at(utc(2027, 1, 28, 22)).generate_cashflows(ctx(utc(2027, 1, 28, 12)), inputs())

    def test_payoff_matches_the_chain_and_never_reuses_the_entry_price(self) -> None:
        holding = holding_at(utc(2027, 1, 28, 22))
        payoff = holding.generate_payoff()
        result = payoff.evaluate({f"{BRENT.instrument_id}:settlement": D("69.80"),
                                  f"{BRENT.instrument_id}:prior_settlement": D("70.50")})
        assert result.value == D(-7000)
        short = fp.PositionLedger.with_accounts({"S": "net"}).record_trade(
            trade(BRENT, "T9", "S", "sell", 2, "70", utc(2027, 1, 27, 15)))
        value = short.holding("S", BRENT, utc(2027, 1, 28)).generate_payoff().evaluate(
            {f"{BRENT.instrument_id}:settlement": D(71), f"{BRENT.instrument_id}:prior_settlement": D(70)})
        assert value.value == D(-2000)


# ----------------------------------------------------------------------------------- engine additions


@dataclass
class Fixings:
    values: dict

    def get_observation(self, reference_id, *, observation_date=None, as_of=None):
        return self.values.get(observation_date)


AVG = fc.average_price_product(product_id="BAV", specification=spec("BAV"), market_reference=MARKET,
                               commodity=CommodityReference(commodity_id="BRENT"),
                               economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD",
                                                              quotation_unit="USD/bbl", tick_size=D("0.01")),
                               observable_id="SYNTHETIC.BRENT", precision=2)
FEB = listed(AVG, fu.FuturesMaturity.monthly(2027, 2), FTD=date(2026, 6, 1), FSD=date(2027, 3, 1),
             LTD=date(2027, 2, 26))


class TestObservationsAndGroups:
    def test_average_final_price_comes_from_observed_fixings_and_stays_an_estimate(self) -> None:
        days = FEB.variant("average_price").fixing_days(FEB)
        provider = Fixings({d: D(70) + i for i, d in enumerate(days[:5])})
        context = ctx(utc(2027, 2, 8, 22), observation_provider=provider)
        needs = [n for n in FEB.required_observables(context) if n.kind == "fixing"]
        assert len(needs) == len(days) and sum(n.met for n in needs) == 5
        resolved = resolve_future(FEB, context)
        assert any(r.requirement_id.endswith("final_average") for r in resolved.unresolved_requirements)
        complete = Fixings({d: D(70) for d in days})
        done = FEB.required_observables(ctx(utc(2027, 3, 2), observation_provider=complete))
        assert all(n.met for n in done if n.kind in ("fixing", "final_average"))

    def test_limit_groups_evaluate_supplied_accounts_together(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"A1": "net", "A2": "net"})
        ledger = ledger.record_trade(trade(BRENT, "T1", "A1", "buy", 5, "70", utc(2027, 1, 27, 15)))
        ledger = ledger.record_trade(trade(BRENT, "T2", "A2", "buy", 5, "70", utc(2027, 1, 27, 15)))
        level = fp.PositionLimitLevel(rule_id="R", rule_version="1", scope="single_month", members=("BZ",),
                                      limit=D(8))
        alone = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), inputs(account_id="A1", ledger=ledger,
                                                                         limit_levels=[level]))
        assert not alone.limits.breaches
        grouped = resolve_future(BRENT, ctx(utc(2027, 1, 28, 22)), inputs(
            account_id="A1", ledger=ledger, limit_levels=[level],
            limit_groups=[fp.AggregationGroup(group_id="GRP", accounts=("A1", "A2"))]))
        (breach,) = grouped.limits.breaches
        assert breach.owner == "GRP" and breach.position == D(10)


def test_settle_fixture_is_shared() -> None:
    assert fs.SettlementPriceBook.of([settle(27, "70.50")]).prices
