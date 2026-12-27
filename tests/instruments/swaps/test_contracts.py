"""Swap contract variants (section 6)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.conventions.settlement.enums import SettlementMethod
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.cashflows.schedules.payment_lags import PaymentLag
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.contracts.common import settlements_by_payment_date
from commodex.instruments.swaps.contracts.contracts_for_difference import (
    short_dated_differential,
    strike_price_contract,
)
from commodex.instruments.swaps.contracts.cross_currency import cross_currency_swap
from commodex.instruments.swaps.contracts.differential import differential_swap
from commodex.instruments.swaps.contracts.fixed_floating import (
    fixed_floating_swap,
    floating_receiver_settlements,
)
from commodex.instruments.swaps.contracts.index import index_swap
from commodex.instruments.swaps.contracts.physical_exchange import (
    PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE,
    CashDifferential,
    DeliveryCommitment,
    ObligationKind,
    PhysicalExchange,
)
from commodex.instruments.swaps.contracts.prepaid import PREPAID_LEG, prepaid_swap
from commodex.instruments.swaps.contracts.production_linked import (
    production_linked_swap,
    production_quantity,
)
from commodex.instruments.swaps.enums import AmountStatus, LegStructure, PaymentClass
from commodex.instruments.swaps.exceptions import InvalidSwapContractError
from commodex.instruments.swaps.legs.base import LegInputs, volume_key
from commodex.instruments.swaps.terms import SwapFxTerms, SwapSettlementTerms
from commodex.instruments.swaps.types import LegQuantityRule, LegSchedule

SPEC = SpecificationReference(specification_id="SYNTHETIC.SWAP")
BRENT = CommodityReference(commodity_id="BRENT")
DATED = BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl")
FORWARD = BenchmarkReference(benchmark_id="SYN.FWD", currency="USD", unit="bbl")
WTI = BenchmarkReference(benchmark_id="SYN.WTI", currency="USD", unit="bbl")
POWER = BenchmarkReference(benchmark_id="SYN.POWER", currency="EUR", unit="MWh")
SOFR = BenchmarkReference(benchmark_id="SYN.SOFR", currency="USD")
INDEX = BenchmarkReference(benchmark_id="SYN.INDEX", currency="USD")
MONTHLY = LegSchedule(frequency="monthly", payment_lag=PaymentLag(offset=5))
QUARTERLY = LegSchedule(frequency="quarterly", payment_lag=PaymentLag(offset=5))
DATES = {"specification": SPEC, "trade_date": date(2026, 12, 1), "effective_date": date(2027, 1, 1)}


def weekdays(start: date, end: date):
    return [d for d in (start + timedelta(days=i) for i in range((end - start).days + 1)) if d.weekday() < 5]


def flat(benchmark_id: str, months: dict[int, str]) -> dict:
    """Every weekday of each 2027 month fixed at one price, so the month's average is that price."""
    series = {}
    for month, price in months.items():
        end = (date(2027, month + 1, 1) if month < 12 else date(2028, 1, 1)) - timedelta(days=1)
        series.update(dict.fromkeys(weekdays(date(2027, month, 1), end), D(price)))
    return {benchmark_id: series}


def three_month_swap(**overrides):
    terms = {"instrument_id": "SWP-1", **DATES, "termination_date": date(2027, 3, 31), "commodity": BRENT,
             "benchmark": DATED, "currency": "USD", "schedule": MONTHLY, "fixed_price": "70", "quantity": "10000",
             "unit": "bbl"}
    return fixed_floating_swap(**{**terms, **overrides})


class TestFixedFloating:
    def test_the_three_month_example(self) -> None:
        inputs = LegInputs(fixings=flat("SYN.DATED", {1: "78", 2: "66", 3: "71"}))
        rows = floating_receiver_settlements(three_month_swap(), inputs)
        assert [r.net for r in rows] == [D("80000.00"), D("-40000.00"), D("10000.00")]
        assert sum(r.net for r in rows) == D("50000.00")
        assert [r.gross_paid for r in rows] == [D("700000.00")] * 3
        assert [r.gross_received for r in rows] == [D("780000.00"), D("660000.00"), D("710000.00")]
        assert all(r.status is AmountStatus.RESOLVED for r in rows)

    def test_negative_floating_price_makes_the_fixed_payer_pay_both_legs(self) -> None:
        inputs = LegInputs(fixings=flat("SYN.DATED", {1: "-5", 2: "70", 3: "70"}))
        january = floating_receiver_settlements(three_month_swap(), inputs)[0]
        floating = next(a for a in january.amounts if a.leg_id == "FLOATING")
        assert floating.price == D(-5) and floating.amount == D("-50000.00")  # no floor at zero
        assert january.net == D("-750000.00") and january.gross_paid == D("750000.00")
        assert january.gross_received == 0

    def test_a_missing_fixing_holds_the_net_back(self) -> None:
        inputs = LegInputs(fixings=flat("SYN.DATED", {1: "78"}))
        rows = floating_receiver_settlements(three_month_swap(), inputs)
        assert rows[0].net == D("80000.00")
        february = rows[1]
        assert february.net is None and february.status is AmountStatus.UNRESOLVED
        assert february.missing  # the gross fixed amount is never reported as the net

    def test_legs_keep_their_own_frequencies(self) -> None:
        with pytest.raises(InvalidSwapContractError):  # 10,000 bbl a quarter is not 10,000 bbl a month
            three_month_swap(schedule=QUARTERLY, floating_schedule=MONTHLY)
        daily = LegQuantityRule(kind="rate_based", unit="bbl", rate="1000", rate_basis="calendar_days")
        swap = three_month_swap(schedule=QUARTERLY, floating_schedule=MONTHLY, quantity=None, unit=None,
                                quantity_rule=daily)
        assert len(swap.periods("FIXED")) == 1 and len(swap.periods("FLOATING")) == 3
        inputs = LegInputs(fixings=flat("SYN.DATED", {1: "78", 2: "66", 3: "71"}))
        rows = floating_receiver_settlements(swap, inputs)
        assert swap.periods("FIXED")[0].payment_date == swap.periods("FLOATING")[2].payment_date
        assert [r.net for r in rows] == [D("2418000.00"), D("1848000.00"), D("2201000.00") - D("6300000.00")]
        assert sum(r.net for r in rows) == D("167000.00")  # 90,000 bbl: floating 6,467,000 less fixed 6,300,000
        assert swap.classification.leg_structure is LegStructure.FIXED_FLOATING


class TestFloatingVariants:
    def test_basis_swap_with_a_spread(self) -> None:
        swap = basis_swap(instrument_id="BAS-1", **DATES, termination_date=date(2027, 1, 31), commodity=BRENT,
                          first_benchmark=DATED, second_benchmark=WTI, currency="USD", schedule=MONTHLY,
                          quantity="1000", unit="bbl", spread="-1.50", common_pricing="common_pricing")
        inputs = LegInputs(fixings={**flat("SYN.DATED", {1: "80"}), **flat("SYN.WTI", {1: "77"})})
        row = settlements_by_payment_date(swap, "payer", inputs)[0]
        assert row.net == D("-1500.00")  # pays (80 - 1.50) and receives 77 on 1,000 bbl
        assert swap.classification.leg_structure is LegStructure.FLOATING_FLOATING
        with pytest.raises(InvalidSwapContractError):
            basis_swap(instrument_id="BAS-2", **DATES, termination_date=date(2027, 1, 31), commodity=BRENT,
                       first_benchmark=DATED, second_benchmark=DATED, currency="USD", schedule=MONTHLY,
                       quantity="1", unit="bbl")

    def test_differential_swap_allows_negative_spreads(self) -> None:
        swap = differential_swap(instrument_id="DIF-1", **DATES, termination_date=date(2027, 1, 31),
                                 commodity=BRENT, long_benchmark=WTI, short_benchmark=DATED,
                                 fixed_differential="-3", currency="USD", schedule=MONTHLY, quantity="1000",
                                 unit="bbl", common_pricing="separate_pricing")
        inputs = LegInputs(fixings={**flat("SYN.DATED", {1: "80"}), **flat("SYN.WTI", {1: "76"})})
        row = settlements_by_payment_date(swap, "fixed_payer", inputs)[0]
        assert row.net == D("-1000.00")  # receives (76 - 80) = -4, pays -3: 1,000 x (-4 - -3)

    def test_short_dated_differential_is_weekly(self) -> None:
        weekly = LegSchedule(frequency="weekly", payment_lag=PaymentLag(offset=2))
        swap = short_dated_differential(instrument_id="CFD-1", **DATES, termination_date=date(2027, 1, 14),
                                        commodity=BRENT, reference=DATED, forward_reference=FORWARD,
                                        differential="0.40", currency="USD", schedule=weekly, quantity="100000",
                                        unit="bbl", common_pricing="common_pricing")
        assert len(swap.periods("FIRST")) == 2
        days = weekdays(date(2027, 1, 1), date(2027, 1, 14))
        inputs = LegInputs(fixings={"SYN.DATED": dict.fromkeys(days, D(81)),
                                    "SYN.FWD": dict.fromkeys(days, D(80))})
        rows = settlements_by_payment_date(swap, "payer", inputs)
        assert [r.net for r in rows] == [D("-60000.00")] * 2  # pays 81, receives 80.40


class TestReturnAndCurrency:
    def test_excess_and_total_return(self) -> None:
        common = {"instrument_id": "IDX-1", **DATES, "termination_date": date(2027, 3, 31), "commodity": CommodityReference(commodity_id="SYN.ENERGY.INDEX"),
                  "index": INDEX, "initial_level": "100", "notional": "1000000", "currency": "USD", "schedule": QUARTERLY}
        excess = index_swap(**common, fee_rate="0.004")
        inputs = LegInputs(fixings={"SYN.INDEX": {date(2027, 3, 31): D(103)}})
        row = settlements_by_payment_date(excess, "receiver", inputs)[0]
        assert row.net == D("30000.00") - D("1000.00")  # 3% return less 0.40% x 90/360
        total = index_swap(**common, return_type="total", financing_benchmark=SOFR, spread="0.001")
        assert total.leg("FINANCING").price_rule.observed
        with pytest.raises(InvalidSwapContractError):
            index_swap(**common, return_type="total", fee_rate="0.004")
        with pytest.raises(InvalidSwapContractError):
            index_swap(**common)

    def test_cross_currency_legs_never_net(self) -> None:
        settlement = SwapSettlementTerms(fx=(SwapFxTerms(kind="floating_fixing", base="EUR", quote="USD",
                                                         fixing_source="SYN.ECB"),))
        swap = cross_currency_swap(instrument_id="XCY-1", **DATES, termination_date=date(2027, 1, 31),
                                   commodity=BRENT, benchmark=DATED, fixed_price="65", fixed_currency="EUR",
                                   schedule=MONTHLY, quantity="1000", unit="bbl", settlement_terms=settlement)
        inputs = LegInputs(fixings=flat("SYN.DATED", {1: "70"}))
        rows = settlements_by_payment_date(swap, "fixed_payer", inputs)
        assert {r.currency for r in rows} == {"EUR", "USD"} and len(rows) == 2
        assert {r.currency: r.net for r in rows} == {"EUR": D("-65000.00"), "USD": D("70000.00")}
        with pytest.raises(InvalidSwapContractError):
            cross_currency_swap(instrument_id="XCY-2", **DATES, termination_date=date(2027, 1, 31),
                                commodity=BRENT, benchmark=DATED, fixed_price="65", fixed_currency="USD",
                                schedule=MONTHLY, quantity="1000", unit="bbl")


class TestVolumeLinked:
    def test_strike_price_contract_on_metered_output(self) -> None:
        days = weekdays(date(2027, 1, 1), date(2027, 1, 31))
        swap = strike_price_contract(instrument_id="SPC-1", **DATES, termination_date=date(2027, 2, 28),
                                     commodity=CommodityReference(commodity_id="POWER"), reference=POWER,
                                     strike_price="85", currency="EUR", schedule=MONTHLY, unit="MWh",
                                     production_key="SYN.WINDFARM", averaging="arithmetic_mean")
        inputs = LegInputs(fixings={"SYN.POWER": dict.fromkeys(days, D(100))},
                           volumes={volume_key("SYN.WINDFARM", date(2027, 1, 1), date(2027, 1, 31)): "2000"})
        january, february = settlements_by_payment_date(swap, "supplier", inputs)
        assert january.net == D("-30000.00")  # market above strike: the generator pays 2,000 x 15 back
        assert february.net is None and any("SYN.WINDFARM" in m for m in february.missing)

    def test_production_linked_legs_read_one_report(self) -> None:
        swap = production_linked_swap(instrument_id="PRD-1", **DATES, termination_date=date(2027, 1, 31),
                                      commodity=BRENT, benchmark=DATED, fixed_price="70", currency="USD",
                                      schedule=MONTHLY, production_key="SYN.FIELD", unit="bbl", share="0.5")
        inputs = LegInputs(fixings=flat("SYN.DATED", {1: "72"}),
                           volumes={volume_key("SYN.FIELD", date(2027, 1, 1), date(2027, 1, 31)): "8000"})
        row = floating_receiver_settlements(swap, inputs)[0]
        assert row.net == D("8000.00")  # 4,000 bbl x (72 - 70)

    def test_prepaid_swap(self) -> None:
        swap = prepaid_swap(instrument_id="PRE-1", **DATES, termination_date=date(2027, 3, 31), commodity=BRENT,
                            benchmark=DATED, prepaid_price="60", currency="USD", schedule=MONTHLY,
                            quantity="10000", unit="bbl")
        prepaid = swap.periods(PREPAID_LEG)
        assert len(prepaid) == 1 and prepaid[0].quantity == D(30000)
        assert prepaid[0].payment_date == date(2027, 1, 1)
        assert swap.classification.payment is PaymentClass.UPFRONT
        rows = settlements_by_payment_date(swap, "buyer", LegInputs(fixings=flat("SYN.DATED", {1: "70"})))
        assert rows[0].payment_date == date(2027, 1, 1) and rows[0].net == D("-1800000.00")
        assert rows[1].net == D("700000.00")
        with pytest.raises(InvalidSwapContractError):
            prepaid_swap(instrument_id="PRE-2", **DATES, termination_date=date(2027, 3, 31), commodity=BRENT,
                         benchmark=DATED, prepaid_price="60", currency="USD", schedule=MONTHLY,
                         quantity_rule=production_quantity(production_key="SYN.FIELD", unit="bbl"))


def commitment(cid, deliverer, receiver, **extra):
    terms = {"commodity": BRENT, "quantity": "50000", "unit": "bbl", "delivery_start": date(2027, 3, 1),
             "delivery_end": date(2027, 3, 5), "location": "SYN.TERMINAL.A", "grade": "SYN.LIGHT"}
    return DeliveryCommitment(commitment_id=cid, deliverer=deliverer, receiver=receiver, **{**terms, **extra})


class TestPhysicalExchange:
    def test_location_exchange_with_a_differential(self) -> None:
        exchange = PhysicalExchange(
            exchange_id="EXP-1", kind="location", specification=SPEC, trade_date=date(2027, 1, 10),
            first=commitment("A", "seller", "buyer"),
            second=commitment("B", "buyer", "seller", location="SYN.TERMINAL.B"),
            differential=CashDifferential(payer="buyer", receiver="seller", currency="USD",
                                          payment_date=date(2027, 3, 20), per_unit="0.35"))
        obligations = exchange.obligations()
        assert [o.kind for o in obligations] == [ObligationKind.DELIVERY, ObligationKind.DELIVERY,
                                                 ObligationKind.PAYMENT]
        assert obligations[-1].amount == D("17500.00")
        assert exchange.lifecycle_profile is PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE
        assert SettlementMethod.PHYSICAL in PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE.supported_settlement_methods
        assert PHYSICAL_EXCHANGE_LIFECYCLE_PROFILE.supports_physical_delivery
        assert exchange.reference.instrument_id == "EXP-1"

    def test_each_kind_checks_what_differs(self) -> None:
        base = {"exchange_id": "EXP-2", "specification": SPEC, "trade_date": date(2027, 1, 10)}
        with pytest.raises(InvalidSwapContractError):  # a location swap at one location
            PhysicalExchange(**base, kind="location", first=commitment("A", "seller", "buyer"),
                             second=commitment("B", "buyer", "seller"))
        PhysicalExchange(**base, kind="quality", first=commitment("A", "seller", "buyer"),
                         second=commitment("B", "buyer", "seller", grade="SYN.SOUR"))
        PhysicalExchange(**base, kind="time", first=commitment("A", "seller", "buyer"),
                         second=commitment("B", "buyer", "seller", delivery_start=date(2027, 6, 1),
                                           delivery_end=date(2027, 6, 5)))
        with pytest.raises(InvalidSwapContractError):  # the same party on both sides
            PhysicalExchange(**base, kind="time", first=commitment("A", "seller", "buyer"),
                             second=commitment("B", "seller", "buyer", delivery_start=date(2027, 6, 1),
                                               delivery_end=date(2027, 6, 5)))
        with pytest.raises(InvalidSwapContractError):  # different quantities
            PhysicalExchange(**base, kind="quality", first=commitment("A", "seller", "buyer"),
                             second=commitment("B", "buyer", "seller", grade="SYN.SOUR", quantity="40000"))

    def test_precious_metal_spot_forward(self) -> None:
        gold = CommodityReference(commodity_id="GOLD")
        near = commitment("SPOT", "seller", "buyer", commodity=gold, quantity="1000", unit="ozt",
                          delivery_start=date(2027, 1, 12), delivery_end=date(2027, 1, 12), location="SYN.VAULT",
                          grade="SYN.GOOD_DELIVERY", price="2000.00", price_currency="USD")
        far = commitment("FORWARD", "buyer", "seller", commodity=gold, quantity="1000", unit="ozt",
                         delivery_start=date(2027, 7, 12), delivery_end=date(2027, 7, 12), location="SYN.VAULT",
                         grade="SYN.GOOD_DELIVERY", price="2045.50", price_currency="USD")
        exchange = PhysicalExchange(exchange_id="SF-1", kind="spot_forward", specification=SPEC,
                                    trade_date=date(2027, 1, 10), first=near, second=far)
        payments = [o for o in exchange.obligations() if o.kind is ObligationKind.PAYMENT]
        assert [(str(o.obligor), o.amount) for o in payments] == [("buyer", D("2000000.00")),
                                                                 ("seller", D("2045500.00"))]
        with pytest.raises(InvalidSwapContractError):  # far leg before near leg
            PhysicalExchange(exchange_id="SF-2", kind="spot_forward", specification=SPEC,
                             trade_date=date(2027, 1, 10), first=far, second=near)
