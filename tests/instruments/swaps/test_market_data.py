"""Swap pricing interfaces (section 20): separate price fields, market data needs, suitability, valuation inputs."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.curves import CurveDeclaration, CurveKind
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.futures.market_data import (
    CurveDeclaration as FuturesCurveDeclaration,
)
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.contracts.production_linked import (
    production_linked_swap,
)
from commodex.instruments.swaps.enums import CommonPricing, FeatureKind
from commodex.instruments.swaps.exceptions import SwapValidationError
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.market_data import (
    DiscountFactor,
    ForwardPoint,
    SwapPrice,
    SwapPriceField,
    formula_suitability,
    market_data_requirements,
    resolution_prices,
    valuation_inputs,
)
from commodex.instruments.swaps.pricing.futures_based import pin_schedule
from commodex.instruments.swaps.resolution import SwapResolutionInputs
from commodex.instruments.swaps.terms import SwapFeature

sys.path.insert(0, str(Path(__file__).parent))
from test_pricing import TestFuturesBased
from test_settlement import BRENT, DATES, MONTHLY, eur_floating_swap, month, swap

FORWARD = CurveDeclaration(curve_id="SYN.FWD", kind="forward_prices", commodity_id="BRENT", currency="USD")
FUTURES = CurveDeclaration(curve_id="SYN.FUT", kind="futures_prices", commodity_id="BRENT", currency="USD")


def at(m: int, d: int, hour: int = 18) -> datetime:
    return datetime(2027, m, d, hour, tzinfo=UTC)


def ctx(m: int, d: int, **kw) -> SwapContext:
    return SwapContext(as_of=at(m, d), **kw)


def mid_feb() -> SwapResolutionInputs:
    return SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1) + month(2)[:12],
                                                                                       D(78))}))


class TestCurves:
    def test_curve_declaration_is_shared_with_futures(self) -> None:
        assert FuturesCurveDeclaration is CurveDeclaration
        assert FUTURES.futures_equivalent and not FORWARD.futures_equivalent
        with pytest.raises(TypeError):
            CurveDeclaration(curve_id="C", commodity_id="BRENT", currency="USD")  # kind must be declared


class TestPrices:
    def test_each_price_field_is_kept_apart(self) -> None:
        q1 = swap(instrument_id="MD-1")
        market_price = SwapPrice(field="market_swap_price", value="76.40", currency="USD", source="SYN.BROKER",
                                 instrument_id="MD-1", observed_at=at(2, 16, 16), received_at=at(2, 16, 17))
        late = SwapPrice(field="market_swap_price", value="77", currency="USD", source="SYN.BROKER",
                         instrument_id="MD-1", observed_at=at(2, 17, 16), received_at=at(2, 17, 17))
        assert resolution_prices(q1, ctx(2, 16), mid_feb()).of("running_average") == ()  # defer: no estimate
        prices = resolution_prices(q1, ctx(2, 16, missing_data_policy="provisional"), mid_feb(),
                                   extra=[market_price, late])
        assert [p.value for p in prices.of("contract_fixed_price")] == [D(70)] * 3  # never the market price
        assert len(prices.of("fixing")) == len(month(1)) + 12
        (jan,) = prices.of("period_price")
        (feb,) = prices.of("running_average")
        assert (jan.value, feb.value) == (D(78), D(78)) and jan.period_id != feb.period_id
        assert prices.known_at(at(2, 16)).of("market_swap_price") == (market_price,)

    def test_forward_prices_name_their_curve(self) -> None:
        with pytest.raises(SwapValidationError, match="declared curve"):
            SwapPrice(field=SwapPriceField.FORWARD_PRICE, value="80", currency="USD", source="X", on=date(2027, 3, 1))


class TestSuitability:
    def test_plain_fixed_floating_suits_the_formula(self) -> None:
        verdict = formula_suitability(swap(instrument_id="MD-2"))
        assert verdict.suitable and verdict.reasons == ()

    def test_features_quantos_production_and_basis_are_flagged(self) -> None:
        capped = swap(instrument_id="MD-3", features=(SwapFeature(feature_id="CAP-1", kind=FeatureKind.BOUNDED,
                                                                  holder="fixed_payer", terms={"cap": "90"}),))
        assert any("CAP-1" in r for r in formula_suitability(capped).reasons)
        assert any("quanto" in r for r in formula_suitability(eur_floating_swap()).reasons)
        output = production_linked_swap(
            instrument_id="MD-4", **DATES, termination_date=date(2027, 1, 31), commodity=BRENT,
            benchmark=BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl"), fixed_price="70",
            currency="USD", schedule=MONTHLY, production_key="FIELD-1", unit="bbl", share="0.5")
        assert any("production" in r for r in formula_suitability(output).reasons)
        basis = basis_swap(instrument_id="MD-5", **DATES, termination_date=date(2027, 2, 28), commodity=BRENT,
                           first_benchmark=BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl"),
                           second_benchmark=BenchmarkReference(benchmark_id="SYN.HUB", currency="USD", unit="bbl"),
                           currency="USD", schedule=MONTHLY, quantity="10000", unit="bbl",
                           common_pricing=CommonPricing.APPLIES)
        assert not formula_suitability(basis).suitable


class TestRequirements:
    def test_forwards_for_open_days_and_discounting_for_unpaid_periods(self) -> None:
        q1 = swap(instrument_id="MD-6")
        needs = market_data_requirements(q1, ctx(2, 16), mid_feb(), valuation_currency="EUR")
        forwards = [n for n in needs if n.role == "forward_price"]
        assert [len(n.dates) for n in forwards] == [8, len(month(3))]
        assert all(n.subject_id == "SYN.DATED" for n in forwards)
        discounts = {(n.leg_id, n.dates[0]) for n in needs if n.role == "discount"}
        assert len(discounts) == 4  # February and March, both legs; January is already paid out by now
        assert {n.subject_id for n in needs if n.role == "fx"} == {"USD/EUR"}

    def test_futures_priced_days_need_their_pinned_contract(self) -> None:
        jan = swap(instrument_id="MD-7", termination_date=date(2027, 1, 31))
        period = jan.periods("FLOATING")[0]
        schedule = pin_schedule(TestFuturesBased().rule(), date(2027, 1, 1), date(2027, 1, 31),
                                (TestFuturesBased.FEB, TestFuturesBased.MAR, TestFuturesBased.APR))
        inputs = SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1)[:5], D(70))}),
                                      pinned={("FLOATING", period.period_id): schedule})
        forwards = [n for n in market_data_requirements(jan, ctx(1, 8), inputs) if n.role == "forward_price"]
        assert {n.subject_id for n in forwards} == {"SYN.CL.2027-02", "SYN.CL.2027-03"}
        assert all(n.curve_kind is CurveKind.FUTURES_PRICES for n in forwards)


class TestValuationInputs:
    def points(self, days, value="80", curve=FORWARD, subject="SYN.DATED", received=None):
        return [ForwardPoint(curve=curve, subject_id=subject, on=d, value=D(value), as_of=at(2, 16, 12),
                             received_at=received or at(2, 16, 12)) for d in days]

    def test_expected_average_combines_known_fixings_and_forwards(self) -> None:
        q1 = swap(instrument_id="MD-8", termination_date=date(2027, 2, 28))
        discount = DiscountFactor(curve_id="SYN.USD", currency="USD", payment_date=q1.periods("FLOATING")[1]
                                  .payment_date, value="0.995", as_of=at(2, 16, 12), received_at=at(2, 16, 12))
        result = valuation_inputs(q1, ctx(2, 16), mid_feb(), forward_points=self.points(month(2)[12:]),
                                  discount_factors=[discount])
        feb = next(p for p in result.periods if p.leg_id == "FLOATING" and not p.determined)
        assert feb.expected_average == (12 * D(78) + 8 * D(80)) / 20 == D("78.8")
        assert (feb.fixed_price, feb.quantity, feb.discount_factor) == (D(70), D(10000), discount)
        assert len(feb.known_fixings) == 12 and len(feb.open_days) == 8 and feb.missing == ()
        assert result.suitability.suitable

    def test_missing_forwards_leave_the_expectation_open(self) -> None:
        q1 = swap(instrument_id="MD-9", termination_date=date(2027, 2, 28))
        late = self.points(month(2)[12:], received=at(2, 20))
        result = valuation_inputs(q1, ctx(2, 16), mid_feb(), forward_points=self.points(month(2)[12:19]) + late)
        feb = next(p for p in result.periods if p.leg_id == "FLOATING" and not p.determined)
        assert feb.expected_average is None
        assert any(m.startswith("forward price for SYN.DATED") for m in feb.missing)
        assert any("after the cutoff" in d for d in result.diagnostics) and not result.complete

    def test_supplied_weights_are_used(self) -> None:
        q1 = swap(instrument_id="MD-10", termination_date=date(2027, 2, 28))
        days = month(2)
        inputs = SwapResolutionInputs(market=LegInputs(
            fixings={"SYN.DATED": dict.fromkeys(month(1) + days[:12], D(78))},
            weights={"SYN.DATED": {d: D(1) if i < 12 else D(3) for i, d in enumerate(days)}}))
        result = valuation_inputs(q1, ctx(2, 16), inputs, forward_points=self.points(days[12:]))
        feb = next(p for p in result.periods if p.leg_id == "FLOATING" and not p.determined)
        assert feb.weight_basis == "supplied"
        assert feb.expected_average == (12 * D(78) + 24 * D(80)) / 36

    def test_a_forward_curve_on_a_futures_contract_is_flagged(self) -> None:
        jan = swap(instrument_id="MD-11", termination_date=date(2027, 1, 31))
        period = jan.periods("FLOATING")[0]
        schedule = pin_schedule(TestFuturesBased().rule(), date(2027, 1, 1), date(2027, 1, 31),
                                (TestFuturesBased.FEB, TestFuturesBased.MAR, TestFuturesBased.APR))
        inputs = SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(month(1)[:5], D(70))}),
                                      pinned={("FLOATING", period.period_id): schedule})
        open_days = month(1)[5:]
        points = [ForwardPoint(curve=FORWARD, subject_id=str(schedule.pin_on(d).instrument_id), on=d, value=D(71),
                               as_of=at(1, 8, 12), received_at=at(1, 8, 12)) for d in open_days]
        result = valuation_inputs(jan, ctx(1, 8), inputs, forward_points=points)
        assert any("no convexity adjustment" in d for d in result.diagnostics)
        floating = next(p for p in result.periods if p.leg_id == "FLOATING")
        assert floating.expected_average is None  # forward-curve points on futures contracts are not used
        allowed = valuation_inputs(jan, ctx(1, 8), inputs, forward_points=points,
                                   allow_forward_curve_for_futures=True)
        floating = next(p for p in allowed.periods if p.leg_id == "FLOATING")
        assert floating.expected_average == (5 * D(70) + len(open_days) * D(71)) / len(month(1))
        adjusted = CurveDeclaration(curve_id="SYN.FWD.ADJ", kind="forward_prices", commodity_id="BRENT",
                                    currency="USD", convexity_adjustment="SYN.CONVEXITY.1")
        points = [ForwardPoint(curve=adjusted, subject_id=p.subject_id, on=p.on, value=p.value, as_of=p.as_of,
                               received_at=p.received_at) for p in points]
        floating = next(p for p in valuation_inputs(jan, ctx(1, 8), inputs, forward_points=points).periods
                        if p.leg_id == "FLOATING")
        assert floating.expected_average is not None

    def test_several_benchmarks_combine_with_the_leg_weights(self) -> None:
        from commodex.instruments.swaps.contracts.common import (
            build_leg,
            build_swap,
            constant_quantity,
        )
        from commodex.instruments.swaps.legs.fixed import fixed_rule
        from commodex.instruments.swaps.legs.floating import floating_rule

        dated = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl")
        hub = BenchmarkReference(benchmark_id="SYN.HUB", currency="USD", unit="bbl")
        fixed = build_leg(leg_id="FIXED", payer="fixed_payer", receiver="floating_payer",
                          rule=fixed_rule(currency="USD", price="70", unit="bbl"),
                          quantity_rule=constant_quantity("10000", "bbl"), schedule=MONTHLY, currency="USD",
                          commodity=BRENT)
        basket = build_leg(leg_id="FLOATING", payer="floating_payer", receiver="fixed_payer",
                           rule=floating_rule(currency="USD", benchmarks=[dated, hub], weights=["0.6", "0.4"],
                                              averaging="arithmetic_mean", unit="bbl"),
                           quantity_rule=constant_quantity("10000", "bbl"), schedule=MONTHLY, currency="USD",
                           commodity=BRENT)
        s = build_swap(instrument_id="MD-12", **DATES, termination_date=date(2027, 1, 31), legs=(fixed, basket),
                       options={}, common_pricing=CommonPricing.APPLIES)
        known = month(1)[:10]
        inputs = SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(known, D(78)),
                                                                "SYN.HUB": dict.fromkeys(known, D(75))}))
        points = (self.points(month(1)[10:], "80", subject="SYN.DATED", received=at(1, 14, 12))
                  + self.points(month(1)[10:], "76", subject="SYN.HUB", received=at(1, 14, 12)))
        floating = next(p for p in valuation_inputs(s, ctx(1, 14), inputs, forward_points=points).periods
                        if p.leg_id == "FLOATING")
        n, k = len(month(1)), len(known)
        dated_avg = (k * D(78) + (n - k) * D(80)) / n
        hub_avg = (k * D(75) + (n - k) * D(76)) / n
        assert floating.expected_average == D("0.6") * dated_avg + D("0.4") * hub_avg

    def test_a_supplied_discount_curve_fills_dates_without_a_factor(self) -> None:
        q1 = swap(instrument_id="MD-13", termination_date=date(2027, 2, 28))

        class Curve:
            def discount_factor(self, currency, payment_date, *, known_at):
                return DiscountFactor(curve_id="SYN.USD.CURVE", currency=currency, payment_date=payment_date,
                                      value="0.99", as_of=at(2, 16, 12), received_at=at(2, 16, 12))

        result = valuation_inputs(q1, ctx(2, 16), mid_feb(), forward_points=self.points(month(2)[12:]),
                                  discount_curve=Curve())
        assert result.complete
        assert {p.discount_factor.curve_id for p in result.periods if p.discount_factor} == {"SYN.USD.CURVE"}
