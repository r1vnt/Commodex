"""Swap contractual exposure (section 16): remaining volume and unfixed quantity, no delta or present value."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.base.enums import FixingStage
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.futures.exposure.fixing import (
    FixingStage as FuturesFixingStage,
)
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.contracts.production_linked import (
    production_linked_swap,
)
from commodex.instruments.swaps.enums import CommonPricing
from commodex.instruments.swaps.exceptions import SwapValidationError
from commodex.instruments.swaps.exposure import (
    QuantityBasis,
    basis_exposures,
    benchmark_totals,
    currency_totals,
    fixing_splits,
    outstanding_exposure,
    remaining_volumes,
    unfixed_by_contract,
)
from commodex.instruments.swaps.legs.base import LegInputs, volume_key
from commodex.instruments.swaps.pricing.averaging import WeightBasis
from commodex.instruments.swaps.pricing.futures_based import pin_schedule
from commodex.instruments.swaps.settlement.determination import PaymentRecord

sys.path.insert(0, str(Path(__file__).parent))
from test_pricing import TestFuturesBased
from test_settlement import BRENT, DATES, MONTHLY, month, swap, weekdays

FEB = {"effective_date": date(2027, 2, 1), "termination_date": date(2027, 2, 28)}
FEB_DAYS = weekdays(date(2027, 2, 1), date(2027, 2, 28))  # 20 fixing days
HOLDER = "fixed_payer"  # pays fixed, receives floating


def floating(splits):
    return [s for s in splits if s.leg_id == "FLOATING"]


def test_the_stages_are_shared_with_futures() -> None:
    assert FixingStage is FuturesFixingStage


class TestFixingSplit:
    def test_twelve_of_twenty_fixings_leave_four_thousand_barrels_unfixed(self) -> None:
        feb = swap(instrument_id="EXP-1", **FEB)
        inputs = LegInputs(fixings={"SYN.DATED": {d: D(70) for d in FEB_DAYS[:12]}})
        (split,) = fixing_splits(feb, as_of=FEB_DAYS[11], perspective=HOLDER, inputs=inputs)
        assert (split.stage, split.observed, split.expected) == (FixingStage.AVERAGING, 12, 20)
        assert (split.quantity, split.fixed_quantity, split.unfixed_quantity) == (D(10000), D(6000), D(4000))
        assert split.fixed_fraction == D("0.6") and split.outstanding_days == tuple(FEB_DAYS[12:])
        (seller,) = fixing_splits(feb, as_of=FEB_DAYS[11], perspective="floating_payer", inputs=inputs)
        assert seller.unfixed_quantity == D(-4000)  # the other side is short the same barrels

    def test_fixings_after_the_cutoff_are_ignored_and_stages_move(self) -> None:
        feb = swap(instrument_id="EXP-2", **FEB)
        every = LegInputs(fixings={"SYN.DATED": {d: D(70) for d in FEB_DAYS}})
        assert fixing_splits(feb, as_of=date(2027, 1, 29), perspective=HOLDER, inputs=every)[0].stage \
            is FixingStage.BEFORE_AVERAGING
        done = fixing_splits(feb, as_of=date(2027, 3, 1), perspective=HOLDER, inputs=every)[0]
        assert done.stage is FixingStage.FINAL and done.unfixed_quantity == 0

    def test_a_weighted_average_splits_by_weight_not_by_count(self) -> None:
        feb = swap(instrument_id="EXP-3", **FEB, averaging="volume_weighted_mean")
        weights = {d: D(2) if i < 12 else D(1) for i, d in enumerate(FEB_DAYS)}
        inputs = LegInputs(fixings={"SYN.DATED": {d: D(70) for d in FEB_DAYS[:12]}},
                           weights={"SYN.DATED": weights})
        (split,) = fixing_splits(feb, as_of=FEB_DAYS[11], perspective=HOLDER, inputs=inputs)
        assert split.weight_basis is WeightBasis.VOLUME
        assert (split.fixed_quantity, split.unfixed_quantity) == (D(7500), D(2500))  # 24 of 32 units of weight
        unknown = LegInputs(fixings=inputs.fixings, weights={"SYN.DATED": dict(list(weights.items())[:12])})
        (open_split,) = fixing_splits(feb, as_of=FEB_DAYS[11], perspective=HOLDER, inputs=unknown)
        assert open_split.unfixed_quantity is None and "weights" in open_split.note

    def test_each_unfixed_day_maps_to_its_pinned_contract(self) -> None:
        jan = swap(instrument_id="EXP-4", termination_date=date(2027, 1, 31))
        period = jan.periods("FLOATING")[0]
        schedule = pin_schedule(TestFuturesBased().rule(), date(2027, 1, 1), date(2027, 1, 31),
                                (TestFuturesBased.FEB, TestFuturesBased.MAR, TestFuturesBased.APR))
        known = month(1)[:5]
        (split,) = fixing_splits(jan, as_of=known[-1], perspective=HOLDER,
                                 inputs=LegInputs(fixings={"SYN.DATED": dict.fromkeys(known, D(70))}),
                                 pinned={("FLOATING", period.period_id): schedule})
        assert split.outstanding_contracts[date(2027, 1, 20)] == "SYN.CL.2027-02"
        assert split.outstanding_contracts[date(2027, 1, 21)] == "SYN.CL.2027-03"
        by_contract = unfixed_by_contract(split)
        # Unfixed days up to the February contract's last trading day stay on it; later ones move to March.
        feb_days = sum(1 for d in split.outstanding_days if d <= date(2027, 1, 20))
        assert (feb_days, len(split.outstanding_days)) == (9, 16)
        # 16 of 21 days unfixed is 10,000 x 16/21 bbl, which has no finite decimal form; each day carries 1/21.
        share = D(10000) / 21
        assert abs(by_contract["SYN.CL.2027-02"] - share * 9) < D("1e-20")
        assert abs(by_contract["SYN.CL.2027-03"] - share * 7) < D("1e-20")
        assert split.exact is False

    def test_production_linked_volume_is_expected_or_actual(self) -> None:
        output = production_linked_swap(instrument_id="EXP-5", **DATES, termination_date=date(2027, 1, 31),
                                        commodity=BRENT, benchmark=BenchmarkReference(benchmark_id="SYN.DATED",
                                                                                      currency="USD", unit="bbl"),
                                        fixed_price="70", currency="USD", schedule=MONTHLY, production_key="FIELD-1",
                                        unit="bbl", share="0.5")
        key = volume_key("FIELD-1", date(2027, 1, 1), date(2027, 1, 31))
        (unknown,) = floating(fixing_splits(output, as_of=date(2027, 1, 4), perspective=HOLDER))
        assert unknown.quantity_basis is QuantityBasis.UNKNOWN and unknown.quantity is None
        (expected,) = floating(fixing_splits(output, as_of=date(2027, 1, 4), perspective=HOLDER,
                                             expected_volumes={key: "8000"}))
        assert expected.quantity_basis is QuantityBasis.EXPECTED and expected.quantity == D(4000)
        (actual,) = floating(fixing_splits(output, as_of=date(2027, 1, 4), perspective=HOLDER,
                                           inputs=LegInputs(volumes={key: D(9000)}), expected_volumes={key: "8000"}))
        assert actual.quantity_basis is QuantityBasis.ACTUAL and actual.quantity == D(4500)


class TestBasis:
    def test_both_benchmarks_are_shown_and_never_netted(self) -> None:
        hub = BenchmarkReference(benchmark_id="SYN.HUB", currency="USD", unit="bbl")
        basis = basis_swap(instrument_id="EXP-6", **DATES, termination_date=date(2027, 2, 28), commodity=BRENT,
                           first_benchmark=BenchmarkReference(benchmark_id="SYN.DATED", currency="USD", unit="bbl"),
                           second_benchmark=hub, currency="USD", schedule=MONTHLY, quantity="10000", unit="bbl",
                           common_pricing=CommonPricing.APPLIES)
        splits = fixing_splits(basis, as_of=date(2026, 12, 31), perspective="receiver")
        views = basis_exposures(basis, splits)
        assert len(views) == 2 and all(v.nettable is False for v in views)
        totals = {t.benchmark_id: t.unfixed_quantity for t in benchmark_totals(splits)}
        assert totals == {"SYN.DATED": D(20000), "SYN.HUB": D(-20000)}  # two lines, not one zero
        with pytest.raises(SwapValidationError, match="several perspectives"):
            benchmark_totals((*splits, *fixing_splits(basis, as_of=date(2026, 12, 31), perspective="payer")))


class TestOutstanding:
    def test_a_determined_unpaid_period_has_currency_and_credit_but_no_commodity_exposure(self) -> None:
        jan = swap(instrument_id="EXP-7", termination_date=date(2027, 2, 28))
        inputs = LegInputs(fixings={"SYN.DATED": {d: D(78) for d in month(1)}})
        result = outstanding_exposure(jan, as_of=date(2027, 2, 3), perspective=HOLDER, inputs=inputs)
        january = result.for_period("FLOATING", jan.periods("FLOATING")[0].period_id)
        assert january["commodity"] == () and january["volumes"] == ()
        (credit,) = january["credit"]
        assert (credit.counterparty, credit.amount) == ("floating_payer", D(780000))
        (cash,) = january["currency"]
        assert cash.amount == D(780000) and cash.determined
        fixed = result.for_period("FIXED", jan.periods("FIXED")[0].period_id)
        assert fixed["credit"] == () and fixed["currency"][0].amount == D(-700000)  # a payable, not credit
        february = result.for_period("FLOATING", jan.periods("FLOATING")[1].period_id)
        assert february["commodity"][0].stage is FixingStage.BEFORE_AVERAGING
        assert february["currency"][0].amount is None
        assert currency_totals(result.currency) == {"USD": None}  # February is not yet known

    def test_payment_removes_the_period(self) -> None:
        jan = swap(instrument_id="EXP-8", termination_date=date(2027, 1, 31))
        inputs = LegInputs(fixings={"SYN.DATED": {d: D(78) for d in month(1)}})
        payments = [PaymentRecord(payment_id=f"P-{leg}", leg_id=leg, period_id=jan.periods(leg)[0].period_id,
                                  amount=D(amount), currency="USD", paid_on=date(2027, 2, 5))
                    for leg, amount in (("FLOATING", 780000), ("FIXED", 700000))]
        result = outstanding_exposure(jan, as_of=date(2027, 2, 8), perspective=HOLDER, inputs=inputs,
                                      payments=payments)
        assert (result.commodity, result.volumes, result.currency, result.credit) == ((), (), (), ())

    def test_remaining_volumes_include_fixed_legs_while_the_period_runs(self) -> None:
        jan = swap(instrument_id="EXP-9", termination_date=date(2027, 2, 28))
        volumes = remaining_volumes(jan, as_of=date(2027, 1, 15), perspective=HOLDER)
        assert {(v.leg_id, v.quantity) for v in volumes} == {("FIXED", D(-10000)), ("FLOATING", D(10000))}
        assert len(volumes) == 4
        later = remaining_volumes(jan, as_of=date(2027, 2, 1) + timedelta(days=1), perspective=HOLDER,
                                  inputs=LegInputs(fixings={"SYN.DATED": {d: D(78) for d in month(1)}}))
        assert len(later) == 2  # January ended and is determined
