"""Section 23: end-to-end scenarios on synthetic data, with no network access.

The core paths (a three-month crude swap resolved from a trade: averages, leg
amounts, netting, missing fixings, independent period states and negative
prices) run end to end here, as do the scenarios with no dedicated test
elsewhere (carbon spread, freight swap from a forward strip, extendible swap,
clean dark spread). Scenarios whose principal behaviour already runs end to
end in a dedicated test are listed in ``SCENARIOS`` with those tests;
``test_every_scenario_is_demonstrated`` checks that each listed test exists,
so the index cannot silently drift from the suite.
"""

from __future__ import annotations

import importlib
import inspect
import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.base.types import PartyReference
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.swaps.adapters.forward_strips import (
    StripSettlement,
    forward_strip_swap,
)
from commodex.instruments.swaps.base import SwapTrade
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.contracts.common import constant_quantity
from commodex.instruments.swaps.enums import (
    CommonPricing,
    FeatureKind,
    LegStructure,
    PeriodFixingState,
    PeriodPaymentState,
)
from commodex.instruments.swaps.features.elections import FeatureElection
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.sectors import (
    CarbonSpreadSwap,
    FreightSwap,
    clean_spread_swap,
)
from commodex.instruments.swaps.structures import ProcessingComponent
from commodex.instruments.swaps.terms import SwapFeature
from commodex.instruments.swaps.validation import FindingKind, validate_elections

sys.path.insert(0, str(Path(__file__).parent))
from test_settlement import DATES, MONTHLY, SPEC, month, swap

BANK, PRODUCER = PartyReference(party_id="SYN.BANK"), PartyReference(party_id="SYN.PRODUCER")


def at(m: int, d: int, hour: int = 18) -> datetime:
    return datetime(2027, m, d, hour, tzinfo=UTC)


def trade(s, trade_id="T-SCN", parties=None) -> SwapTrade:
    return SwapTrade(trade_id=trade_id, instrument=s, executed_at=datetime(2026, 12, 1, 15, tzinfo=UTC),
                     parties=parties or {"fixed_payer": BANK, "floating_payer": PRODUCER})


def fixings(prices: dict[int, str], *, drop: dict[int, int] | None = None) -> SwapResolutionInputs:
    series = {}
    for m, price in prices.items():
        days = month(m)
        for _ in range((drop or {}).get(m, 0)):
            days = days[:-1]
        series.update(dict.fromkeys(days, D(price)))
    return SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": series}))


def payments(resolved) -> list[tuple[date, str, str, D]]:
    return [(o.due_date, o.payer_id, o.receiver_id, o.amount)
            for g in resolved.payable_groups for o in g.output_obligations]


class TestCorePath:
    def test_three_month_crude_swap_resolves_end_to_end(self) -> None:
        resolved = resolve_swap(trade(swap(instrument_id="SCN-1")), SwapContext(as_of=at(4, 30)),
                                fixings({1: "78", 2: "66", 3: "71"}))
        floating = {p.accrual_start.month: p.average for p in resolved.periods if p.leg_id == "FLOATING"}
        assert floating == {1: D(78), 2: D(66), 3: D(71)}
        assert payments(resolved) == [
            (date(2027, 2, 5), "SYN.PRODUCER", "SYN.BANK", D("80000.00")),
            (date(2027, 3, 5), "SYN.BANK", "SYN.PRODUCER", D("40000.00")),
            (date(2027, 4, 7), "SYN.PRODUCER", "SYN.BANK", D("10000.00")),
        ]
        received = sum(a if r == "SYN.BANK" else -a for _, _, r, a in payments(resolved))
        assert received == D(50000)  # the floating receiver's net over the quarter

    def test_one_missing_fixing_leaves_the_group_unresolved_and_pays_no_gross_amount(self) -> None:
        resolved = resolve_swap(trade(swap(instrument_id="SCN-2")), SwapContext(as_of=at(2, 10)),
                                fixings({1: "78"}, drop={1: 1}))
        jan = [g for g in resolved.netting_groups if "2027-02-05" in g.group_key]
        assert jan and not jan[0].output_obligations  # the fixed $700,000 is never shown as payable
        assert not [c for c in resolved.cashflows if c.payment_date == date(2027, 2, 5)
                    and getattr(c.amount, "value", None) is not None and c.amount.value == D(700000)]
        assert resolved.unresolved_requirements

    def test_january_is_payable_while_february_is_fixing(self) -> None:
        resolved = resolve_swap(trade(swap(instrument_id="SCN-3")), SwapContext(as_of=at(2, 16)),
                                SwapResolutionInputs(market=LegInputs(fixings={"SYN.DATED": dict.fromkeys(
                                    month(1) + month(2)[:11], D(78))})))
        jan, feb = (resolved.period("FLOATING", f"FLOATING:00{i}") for i in (0, 1))
        assert jan.payment_state is not PeriodPaymentState.NOT_DUE and feb.fixing_state is PeriodFixingState.IN_PROGRESS
        assert [p[0] for p in payments(resolved)] == [date(2027, 2, 5)]

    def test_a_negative_floating_price_makes_one_party_pay_both_legs(self) -> None:
        resolved = resolve_swap(trade(swap(instrument_id="SCN-4", termination_date=date(2027, 1, 31))),
                                SwapContext(as_of=at(2, 10)), fixings({1: "-5"}))
        assert payments(resolved) == [(date(2027, 2, 5), "SYN.BANK", "SYN.PRODUCER", D("750000.00"))]
        assert resolved.period("FLOATING", "FLOATING:000").average == D(-5)  # never floored at zero


class TestUncoveredScenarios:
    def test_carbon_spread_between_two_schemes(self) -> None:
        eua = BenchmarkReference(benchmark_id="SYN.EUA", currency="EUR", unit="t", commodity_id="EUA")
        uka = BenchmarkReference(benchmark_id="SYN.UKA", currency="EUR", unit="t", commodity_id="UKA")
        base = basis_swap(instrument_id="SCN-CARB", **DATES, termination_date=date(2027, 1, 31),
                          commodity=CommodityReference(commodity_id="EUA"), first_benchmark=eua, second_benchmark=uka, currency="EUR", schedule=MONTHLY,
                          quantity="10000", unit="t", spread="2", common_pricing="common_pricing")
        spread = CarbonSpreadSwap(swap=base, first="SYN.EUA", second="SYN.UKA", first_scheme="SYN.EU.ETS",
                                  second_scheme="SYN.UK.ETS")
        days = month(1)
        resolved = resolve_swap(spread, SwapContext(as_of=at(2, 15)), SwapResolutionInputs(
            trade=trade(spread.swap, parties={"payer": BANK, "receiver": PRODUCER}),
            market=LegInputs(fixings={"SYN.EUA": dict.fromkeys(days, D(80)), "SYN.UKA": dict.fromkeys(days, D(70))})))
        # 10,000 t x ((80 + 2) - 70): the spread sits on FIRST, which the payer pays.
        assert payments(resolved) == [(date(2027, 2, 5), "SYN.BANK", "SYN.PRODUCER", D("120000.00"))]
        with pytest.raises(Exception, match="two schemes or two delivery years"):
            CarbonSpreadSwap(swap=base, first="SYN.EUA", second="SYN.UKA", first_scheme="SYN.EU.ETS",
                             second_scheme="SYN.EU.ETS")

    def test_freight_swap_restated_from_a_forward_strip(self) -> None:
        route = BenchmarkReference(benchmark_id="SYN.ROUTE.C5", currency="USD", unit="t",
                                   commodity_id="FREIGHT")
        legs = [StripSettlement(reference=f"FFA-{m}", period_start=date(2027, m, 1), period_end=month(m)[-1]
                                .replace(day=[31, 28, 31][m - 1]), fixed_price="9.50", quantity="50000")
                for m in (1, 2, 3)]
        restated = forward_strip_swap(legs, instrument_id="SCN-FRT", specification=SPEC,
                                      trade_date=date(2026, 12, 1),
                                      commodity=CommodityReference(commodity_id="FREIGHT"), benchmark=route,
                                      currency="USD", unit="t")
        assert restated.swap.classification.leg_structure is LegStructure.FIXED_FLOATING
        assert len(restated.swap.periods("FLOATING")) == 3 and restated.source_references == ("FFA-1", "FFA-2",
                                                                                              "FFA-3")
        freight = FreightSwap(swap=restated.swap, route="SYN.ROUTE.C5", basis="tonnes")
        resolved = resolve_swap(freight.swap, SwapContext(as_of=at(4, 30)), SwapResolutionInputs(
            market=LegInputs(fixings={"SYN.ROUTE.C5": dict.fromkeys(month(1) + month(2) + month(3), D(10))})))
        assert sum(p.gross_amount for p in resolved.periods if p.leg_id == "FLOATING") == D(1500000)

    def test_extendible_swap_with_a_supplied_election_and_a_missed_deadline(self) -> None:
        right = SwapFeature(feature_id="EXT", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                            terms={"extension_date": "2027-03-31", "notice_days": 10, "extended_termination": "2027-06-30",
                                   "notice_time": "17:00",
                                   "notice_timezone": "Europe/London"})
        s = swap(instrument_id="SCN-EXT", features=(right,))
        valid = FeatureElection(feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 15), decision="extend")
        late = FeatureElection(feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 25), decision="extend")
        wrong = FeatureElection(feature_id="EXT", decided_by="floating_payer", made_at=at(3, 1), decision="extend")
        on_time = resolve_swap(s, SwapContext(as_of=at(3, 20)), SwapResolutionInputs(elections=(valid,)))
        assert not any(d.code == "election_refused" for d in on_time.diagnostics)
        missed = resolve_swap(s, SwapContext(as_of=at(3, 26)), SwapResolutionInputs(elections=(late, wrong)))
        codes = [d.code for d in missed.diagnostics]
        assert codes.count("election_refused") == 2 and "right_lapsed" in codes
        report = validate_elections(s, (late,), known_at=at(3, 26))
        assert [f.kind for f in report.problems] == [FindingKind.INVALID_TERMS]
        assert "after the deadline 2027-03-21 17:00 Europe/London" in report.problems[0].message
        assert validate_elections(s, (), known_at=at(3, 1)).of(FindingKind.UNRESOLVED)  # still to decide
        lapsed = validate_elections(s, (), known_at=at(3, 26))
        assert lapsed.complete and "no extension" in lapsed.notes[0].message  # the default applies, on the record

    def test_conflicting_elections_are_not_applied(self) -> None:
        right = SwapFeature(feature_id="EXT", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                            terms={"extension_date": "2027-03-31", "notice_days": 10,
                                   "extended_termination": "2027-06-30"})
        s = swap(instrument_id="SCN-EXT-2", features=(right,))
        yes = FeatureElection(feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 1), decision="extend")
        no = FeatureElection(feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 2), decision="decline")
        resolved = resolve_swap(s, SwapContext(as_of=at(3, 5)), SwapResolutionInputs(elections=(yes, no)))
        assert "conflicting_elections" in [d.code for d in resolved.diagnostics]
        assert validate_elections(s, (yes, no), known_at=at(3, 5)).of(FindingKind.CONFLICTING)

    def test_clean_dark_spread_adds_a_third_emissions_leg(self) -> None:
        power = BenchmarkReference(benchmark_id="SYN.PWR", currency="USD", unit="MWh", commodity_id="POWER")
        coal = BenchmarkReference(benchmark_id="SYN.COAL", currency="USD", unit="t", commodity_id="COAL")
        carbon = BenchmarkReference(benchmark_id="SYN.EUA", currency="USD", unit="t", commodity_id="EUA")
        clean = clean_spread_swap(
            instrument_id="SCN-DARK", **DATES, termination_date=date(2027, 1, 31), power=power,
            fuel=ProcessingComponent(leg_id="COAL", benchmark=coal, unit="t", ratio="0.4", output=False),
            carbon=carbon, emission_factor="0.9", power_quantity=constant_quantity("1000", "MWh"),
            fixed_spread="0", currency="USD", schedule=MONTHLY, common_pricing=CommonPricing.APPLIES)
        assert {str(leg.leg_id) for leg in clean.swap.legs} >= {"POWER", "COAL", "EMISSIONS"}
        days = month(1)
        resolved = resolve_swap(clean, SwapContext(as_of=at(2, 15)), SwapResolutionInputs(
            trade=trade(clean.swap, parties={"payer": BANK, "receiver": PRODUCER}),
            market=LegInputs(fixings={"SYN.PWR": dict.fromkeys(days, D(70)), "SYN.COAL": dict.fromkeys(days, D(100)),
                                      "SYN.EUA": dict.fromkeys(days, D(20))})))
        gross = {p.leg_id: p.gross_amount for p in resolved.periods}
        assert (gross["COAL"], gross["EMISSIONS"]) == (D(40000), D(18000))  # 400 t of coal; 900 t of allowances
        assert [p[3] for p in payments(resolved)] == [D("12000.00")]  # 70,000 - 40,000 - 18,000


SCENARIOS = {
    "Three-month crude fixed-floating swap": [
        ("test_scenarios", "TestCorePath.test_three_month_crude_swap_resolves_end_to_end"),
        ("test_contracts", "TestFixedFloating.test_the_three_month_example"),
    ],
    "Same swap with one missing fixing": [
        ("test_scenarios", "TestCorePath.test_one_missing_fixing_leaves_the_group_unresolved_and_pays_no_gross_amount"),
    ],
    "January payment due while February is fixing": [
        ("test_scenarios", "TestCorePath.test_january_is_payable_while_february_is_fixing"),
        ("test_settlement", "TestPeriodStates.test_periods_move_independently"),
    ],
    "Negative floating price": [
        ("test_scenarios", "TestCorePath.test_a_negative_floating_price_makes_one_party_pay_both_legs"),
    ],
    "Average over an expiring futures contract": [
        ("test_pipeline_scenarios", "TestOil.test_average_over_an_expiring_futures_contract"),
        ("test_pricing", "TestFuturesBased.test_the_last_trading_day_rule_is_explicit"),
    ],
    "Crack swap with different holidays": [
        ("test_pipeline_scenarios", "TestOil.test_crack_style_basis_with_different_holidays"),
        ("test_pricing", "TestCommonPricing.test_the_two_rules_choose_different_days"),
    ],
    "Quarterly fixed leg against monthly floating leg": [
        ("test_pipeline_scenarios", "TestOil.test_quarterly_fixed_leg_against_monthly_floating_legs"),
        ("test_contracts", "TestFixedFloating.test_legs_keep_their_own_frequencies"),
    ],
    "Gas basis swap": [
        ("test_pipeline_scenarios", "TestGas.test_gas_basis_swap_fixes_its_legs_on_different_dates"),
    ],
    "Oil-linked LNG swap": [
        ("test_pipeline_scenarios", "TestGas.test_oil_linked_lng_swap_with_a_lagged_average"),
        ("test_pricing", "TestFormulas.test_a_floored_oil_linked_leg"),
    ],
    "Peak power swap across a clock change": [
        ("test_pipeline_scenarios", "TestPower.test_base_and_peak_swaps_across_a_clock_change"),
    ],
    "Shaped power swap": [
        ("test_pipeline_scenarios", "TestPower.test_shaped_power_swap_settles_hour_by_hour"),
    ],
    "Virtual power purchase": [
        ("test_pipeline_scenarios", "TestPower.test_virtual_ppa_on_metered_output"),
    ],
    "Spark spread swap": [
        ("test_pipeline_scenarios", "TestPower.test_spark_spread_with_different_leg_quantities"),
    ],
    "Clean dark spread": [
        ("test_scenarios", "TestUncoveredScenarios.test_clean_dark_spread_adds_a_third_emissions_leg"),
    ],
    "Copper average swap": [
        ("test_pipeline_scenarios", "TestMetalsAndAgriculture.test_copper_average_swap"),
    ],
    "Quotational period swap": [
        ("test_pipeline_scenarios", "TestMetalsAndAgriculture.test_quotational_period_swap"),
    ],
    "Soybean crush swap": [
        ("test_pipeline_scenarios", "TestMetalsAndAgriculture.test_soybean_crush_swap"),
    ],
    "Carbon spread swap": [
        ("test_scenarios", "TestUncoveredScenarios.test_carbon_spread_between_two_schemes"),
    ],
    "Freight swap from a forward strip": [
        ("test_scenarios", "TestUncoveredScenarios.test_freight_swap_restated_from_a_forward_strip"),
    ],
    "Index total return swap": [
        ("test_pipeline_scenarios", "TestIndexAndCurrency.test_index_excess_and_total_return_swaps"),
        ("test_legs", "TestTotalReturnAndFinancing.test_fixed_and_floating_financing"),
    ],
    "Quanto swap": [
        ("test_pipeline_scenarios", "TestIndexAndCurrency.test_quanto_swap_pays_each_currency_gross"),
    ],
    "Daily FX conversion against average conversion": [
        ("test_pipeline_scenarios", "TestIndexAndCurrency.test_daily_fx_conversion_against_conversion_of_the_average"),
    ],
    "Amortising producer hedge": [
        ("test_pipeline_scenarios", "TestOil.test_amortising_producer_hedge"),
    ],
    "Benchmark corrected after payment": [
        ("test_pipeline_scenarios", "TestLifecycle.test_benchmark_corrected_after_payment"),
    ],
    "Benchmark ended during the trade": [
        ("test_pipeline_scenarios", "TestLifecycle.test_benchmark_ended_during_the_trade"),
        ("test_pipeline_scenarios", "TestLifecycle.test_benchmark_transition_for_unfixed_periods"),
    ],
    "Partial termination": [
        ("test_pipeline_scenarios", "TestLifecycle.test_partial_termination_reduces_later_payments"),
    ],
    "Novation between periods": [
        ("test_pipeline_scenarios", "TestLifecycle.test_novation_moves_later_payments_to_the_new_party"),
    ],
    "Blend-and-extend": [
        ("test_pipeline_scenarios", "TestLifecycle.test_blend_and_extend_prices_the_remaining_periods"),
    ],
    "Extendible swap": [
        ("test_scenarios", "TestUncoveredScenarios.test_extendible_swap_with_a_supplied_election_and_a_missed_deadline"),
    ],
    "Bilateral collateral call": [
        ("test_context_protocols", "TestCollateral.test_bilateral_call_applies_threshold_minimum_transfer_and_rounding"),
    ],
    "Cleared swap": [
        ("test_pipeline_scenarios", "TestLifecycle.test_cleared_swaps_settle_with_the_clearing_house"),
        ("test_context_protocols", "TestCollateral.test_cleared_margin_reports_shortfall_per_margin_type"),
    ],
    "Precious metal spot-forward exchange": [
        ("test_contracts", "TestPhysicalExchange.test_precious_metal_spot_forward"),
    ],
}

# Not a swap instrument: two linked deliveries with their own obligations, settled outside resolve_swap.
OUTSIDE_THE_PIPELINE = {"Precious metal spot-forward exchange": "a physical exchange, resolved by its obligations"}


def test_every_scenario_is_demonstrated() -> None:
    assert len(SCENARIOS) == 32
    missing = []
    for scenario, tests in SCENARIOS.items():
        for module_name, path in tests:
            owner = importlib.import_module(module_name)
            for part in path.split("."):
                owner = getattr(owner, part, None)
            if owner is None:
                missing.append(f"{scenario}: {module_name}.{path}")
    assert missing == []


def test_every_scenario_runs_end_to_end_through_the_resolution_pipeline() -> None:
    """The first test named for each scenario resolves a swap with ``resolve_swap``, unless it is not a swap."""
    shallow = []
    for scenario, ((module_name, path), *_) in SCENARIOS.items():
        if scenario in OUTSIDE_THE_PIPELINE:
            continue
        owner = importlib.import_module(module_name)
        for part in path.split("."):
            owner = getattr(owner, part)
        if "resolve_swap" not in inspect.getsource(owner):
            shallow.append(f"{scenario}: {module_name}.{path}")
    assert shallow == []
