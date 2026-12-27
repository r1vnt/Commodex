"""Section 24.3: integration checks across packages.

Already covered elsewhere, and not repeated here:
* FixedFloatingSwapPayoff against the cash flow engine: test_generation
  (``test_fixed_floating_payoff_agrees_with_the_leg_engine`` and the multiplier case).
* Batch equals individual resolution: test_support
  (``test_batch_items_equal_individual_resolution``).
* ``generate_lazy_exports.py --check``: tests/test_package_exports.py.
"""

from __future__ import annotations

import ast
import dataclasses
import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.futures import FuturesMaturity
from commodex.instruments.futures import contracts as fc
from commodex.instruments.observables.fixings import pinned
from commodex.instruments.observables.fixings.pinned import ContractListing
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.payoffs.enums import EvaluationMode, EvaluationStatus
from commodex.instruments.payoffs.freight import (
    FreightSwapPayoff,
    FreightSwapPeriodSpec,
)
from commodex.instruments.payoffs.types import PayoffContext
from commodex.instruments.swaps.adapters.forward_strips import (
    StripSettlement,
    forward_strip_swap,
)
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.pricing.averaging import weighted_average
from commodex.instruments.swaps.pricing.futures_based import (
    FuturesPriceRule,
    pin_schedule,
)
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from tests.instruments.futures.test_contracts import average_product, lifecycle, wti

sys.path.insert(0, str(Path(__file__).parent))
from test_pricing import Calendar
from test_settlement import SPEC, month

SWAPS = Path(__file__).parents[3] / "src" / "commodex" / "instruments" / "swaps"
FORBIDDEN = ("spot", "forwards", "futures", "options")


class TestFreightPayoffAgreesWithTheEngine:
    def test_freight_swap_payoff_matches_the_leg_engine_period_by_period(self) -> None:
        route = BenchmarkReference(benchmark_id="SYN.ROUTE.C5", currency="USD", unit="t", commodity_id="FREIGHT")
        ends = {1: 31, 2: 28, 3: 31}
        legs = [StripSettlement(reference=f"FFA-{m}", period_start=date(2027, m, 1),
                                period_end=date(2027, m, ends[m]), fixed_price="9.50", quantity="50000")
                for m in (1, 2, 3)]
        restated = forward_strip_swap(legs, instrument_id="INT-FRT", specification=SPEC,
                                      trade_date=date(2026, 12, 1),
                                      commodity=CommodityReference(commodity_id="FREIGHT"), benchmark=route,
                                      currency="USD", unit="t")
        rates = {d: D(9) + D(i % 7) / 4 for m in (1, 2, 3) for i, d in enumerate(month(m))}
        resolved = resolve_swap(restated.swap, SwapContext(as_of=datetime(2027, 4, 30, 18, tzinfo=UTC)),
                                SwapResolutionInputs(market=LegInputs(fixings={"SYN.ROUTE.C5": rates})))
        payoff = FreightSwapPayoff(payoff_id="INT-FRT", currency="USD", periods=tuple(
            FreightSwapPeriodSpec(period_id=f"M{m}", fixed_rate=D("9.50"), quantity=D(50000),
                                  route_rate_keys=tuple(f"R:{d}" for d in month(m)))
            for m in (1, 2, 3)))
        result = payoff.evaluate(PayoffContext(
            evaluation_mode=EvaluationMode.SCENARIO, effective_at=datetime(2027, 4, 30, tzinfo=UTC),
            knowledge_time=datetime(2027, 4, 30, tzinfo=UTC),
            hypothetical_observations={f"R:{d}": v for d, v in rates.items()}))
        assert result.status is EvaluationStatus.COMPLETE
        floating, fixed = resolved.leg_periods("FLOATING"), resolved.leg_periods("FIXED")
        # The payoff is unrounded; the engine rounds each leg amount to cents (the default rounding term).
        unrounded = [f.quantity * (f.average - x.average) for f, x in zip(floating, fixed, strict=True)]
        assert all(f.quantity == x.quantity for f, x in zip(floating, fixed, strict=True))
        assert [r.value for r in result.component_results] == unrounded
        assert [f.gross_amount for f in floating] == [(f.quantity * f.average).quantize(D("0.01")) for f in floating]
        assert result.value == sum(unrounded)


class TestFutureAndSwapShareAPinnedAverage:
    def test_average_price_future_and_one_period_swap_give_the_same_average(self) -> None:
        days = [date(2027, 2, d) for d in (16, 17, 18, 19, 22, 23)]
        march, april = wti(3, date(2027, 2, 19)), wti(4, date(2027, 3, 22))
        product = average_product(reference_product="CL")
        rules = dataclasses.replace(product.variant("average_price"),
                                    fixings=fc.front_month_fixings(days, [march, april]))
        future = product.create_instrument(maturity=FuturesMaturity.monthly(2027, 2), variants=(rules,),
                                           lifecycle=lifecycle(product="BAV", contract="BAV-2027-02"))
        chain = (ContractListing(instrument_id="CL-2027-03", product_id="CL", maturity="2027-03",
                                 maturity_start=date(2027, 3, 1), last_trading_date=date(2027, 2, 19)),
                 ContractListing(instrument_id="CL-2027-04", product_id="CL", maturity="2027-04",
                                 maturity_start=date(2027, 4, 1), last_trading_date=date(2027, 3, 22)))
        rule = FuturesPriceRule(benchmark_id="SYN.CL.NEARBY", product_id="CL", selection="nearby",
                                last_trading_day="keep_expiring", settlement_calendar=Calendar("SYN.VENUE"))
        schedule = pin_schedule(rule, days[0], days[-1], chain)
        published = {"CL-2027-03:daily_settlement": {d: D("70.10") + D(i) / 10 for i, d in enumerate(days)},
                     "CL-2027-04:daily_settlement": {d: D("70.85") + D(i) / 10 for i, d in enumerate(days)}}
        # The same exact contract on every day, from both packages.
        pinned_by_future = {f.day: str(f.future.instrument_id) for f in rules.fixings}
        assert {d: schedule.pin_on(d).instrument_id for d in days} == pinned_by_future
        series, missing = schedule.series(published)
        assert missing == ()
        future_prices = {d: published[f"{pinned_by_future[d]}:daily_settlement"][d] for d in days}
        assert series == future_prices
        assert rules.average(future, future_prices).value == weighted_average(series)


class TestBoundaries:
    def test_swaps_imports_no_other_instrument_family(self) -> None:
        offenders = []
        for source in sorted(SWAPS.rglob("*.py")):
            package = ["commodex", "instruments", "swaps", *source.relative_to(SWAPS).parts[:-1]]
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    targets = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = package[:len(package) - node.level + 1] if node.level else []
                    targets = [".".join([*base, node.module] if node.module else base)]
                    targets += [f"{targets[0]}.{a.name}" for a in node.names]
                else:
                    continue
                for target in targets:
                    parts = target.split(".")
                    if parts[:2] == ["commodex", "instruments"] and len(parts) > 2 and parts[2] in FORBIDDEN:
                        offenders.append(f"{source.relative_to(SWAPS)}:{node.lineno} {target}")
        assert offenders == []

    def test_the_scan_sees_relative_imports(self) -> None:
        tree = ast.parse("from ...futures import base\nfrom ..legs import fixed\n")
        package = ["commodex", "instruments", "swaps", "pricing"]
        resolved = [".".join([*package[:len(package) - n.level + 1], n.module]) for n in tree.body]
        assert resolved == ["commodex.instruments.futures", "commodex.instruments.swaps.legs"]

    def test_front_month_fixings_agree_from_the_old_and_new_paths(self) -> None:
        march, april = wti(3, date(2027, 2, 19)), wti(4, date(2027, 3, 22))
        days = [date(2027, 2, d) for d in (16, 17, 18, 19, 22, 23)]
        for roll in (0, 1):
            old = fc.front_month_fixings(days, [april, march], roll_before_expiry=roll)
            new = pinned.front_month_fixings(days, [april, march], roll_before_expiry=roll)
            assert [(f.day, str(f.future.instrument_id), f.future.maturity) for f in old] == [
                (f.day, str(f.future.instrument_id), f.future.maturity) for f in new]
