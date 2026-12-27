"""Section 24.2: property-based tests for swaps.

Hypothesis runs derandomised, so every run explores the same examples and a
failure always reproduces. Prices are whole cents and quantities whole units,
so every leg amount is exact and properties are checked with equality, not
tolerances.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from commodex.instruments.base.parties import PartyRole
from commodex.instruments.base.references import BenchmarkReference
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.contracts.basis import basis_swap
from commodex.instruments.swaps.legs.base import LegInputs
from commodex.instruments.swaps.lifecycle import amend_price, terminate_partially
from commodex.instruments.swaps.pricing.averaging import weighted_average
from commodex.instruments.swaps.pricing.disruption import PublishedFixing
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.settlement import netting_groups

sys.path.insert(0, str(Path(__file__).parent))
from test_lifecycle import at, history_for, pay, statuses
from test_settlement import DATES, MONTHLY, month, swap

PROPERTY = settings(derandomize=True, max_examples=30, deadline=None,
                    suppress_health_check=[HealthCheck.too_slow])

cents = st.integers(min_value=-5_000, max_value=20_000).map(lambda c: D(c) / 100)  # -$50.00 to $200.00
positive_cents = st.integers(min_value=1, max_value=20_000).map(lambda c: D(c) / 100)
volumes = st.integers(min_value=1, max_value=50_000).map(D)
months = st.integers(min_value=1, max_value=3)


def jan_to(last: int) -> date:
    return date(2027, last, [31, 28, 31][last - 1])


def inputs(prices: dict[int, D], benchmark: str = "SYN.DATED") -> LegInputs:
    series = {}
    for m, price in prices.items():
        series.update(dict.fromkeys(month(m), price))
    return LegInputs(fixings={benchmark: series})


def received(groups, party: str) -> D:
    """Everything ``party`` receives minus everything it pays, over every payment."""
    total = D(0)
    for group in groups:
        for p in group.payments:
            total += p.amount if p.receiver == party else -p.amount if p.payer == party else 0
    return total


def by_date(groups, party: str) -> dict[date, D]:
    return {g.key.payment_date: received([g], party) for g in groups}


class TestDirectionAndBalance:
    @PROPERTY
    @given(fixed=positive_cents, floating=cents, qty=volumes)
    def test_swapping_payer_and_receiver_reverses_every_payment(self, fixed, floating, qty) -> None:
        terms = {"termination_date": jan_to(1), "fixed_price": str(fixed), "quantity": str(qty)}
        one = netting_groups(swap(instrument_id="P-1", **terms), inputs({1: floating}))
        other = netting_groups(swap(instrument_id="P-1", **terms, fixed_payer=PartyRole.FLOATING_PAYER,
                                    floating_payer=PartyRole.FIXED_PAYER), inputs({1: floating}))
        assert by_date(one, "fixed_payer") == {d: -v for d, v in by_date(other, "fixed_payer").items()}

    @PROPERTY
    @given(fixed=positive_cents, prices=st.lists(cents, min_size=3, max_size=3), qty=volumes)
    def test_the_two_parties_payments_sum_to_zero(self, fixed, prices, qty) -> None:
        groups = netting_groups(swap(instrument_id="P-2", fixed_price=str(fixed), quantity=str(qty)),
                                inputs(dict(zip((1, 2, 3), prices, strict=True))))
        for g in groups:
            for p in g.payments:
                assert p.payer != p.receiver and {p.payer, p.receiver} == set(g.key.parties) and p.amount > 0
        assert received(groups, "fixed_payer") + received(groups, "floating_payer") == 0


class TestLinearity:
    @PROPERTY
    @given(fixed=positive_cents, floating=cents, qty=volumes)
    def test_doubling_every_quantity_doubles_every_unrounded_payment(self, fixed, floating, qty) -> None:
        terms = {"termination_date": jan_to(1), "fixed_price": str(fixed)}
        single = netting_groups(swap(instrument_id="P-3", **terms, quantity=str(qty)), inputs({1: floating}))
        double = netting_groups(swap(instrument_id="P-3", **terms, quantity=str(2 * qty)), inputs({1: floating}))
        for a, b in zip(single, double, strict=True):
            for x, y in zip(a.lines, b.lines, strict=True):
                assert y.unrounded == 2 * x.unrounded

    @PROPERTY
    @given(fixed=positive_cents, prices=st.lists(cents, min_size=3, max_size=3), qty=volumes)
    def test_net_is_the_signed_sum_of_its_gross_legs(self, fixed, prices, qty) -> None:
        groups = netting_groups(swap(instrument_id="P-4", fixed_price=str(fixed), quantity=str(qty)),
                                inputs(dict(zip((1, 2, 3), prices, strict=True))))
        for g in groups:
            assert g.payable and g.net == sum(line.amount for line in g.lines)
            assert sorted(g.payments[0].lines if g.payments else ()) == sorted(
                (line.leg_id, line.period_id) for line in g.lines) or g.net == 0

    @PROPERTY
    @given(price=cents, qty=volumes, last=months)
    def test_equal_fixed_and_floating_prices_pay_nothing(self, price, qty, last) -> None:
        groups = netting_groups(swap(instrument_id="P-5", termination_date=jan_to(last), fixed_price=str(price),
                                     quantity=str(qty)), inputs(dict.fromkeys(range(1, last + 1), price)))
        assert all(g.net == 0 and not g.payments for g in groups)

    @PROPERTY
    @given(fixed=positive_cents, prices=st.lists(cents, min_size=3, max_size=3), qty=volumes)
    def test_a_swap_is_the_sum_of_its_single_period_swaps(self, fixed, prices, qty) -> None:
        market = inputs(dict(zip((1, 2, 3), prices, strict=True)))
        terms = {"fixed_price": str(fixed), "quantity": str(qty)}
        whole = by_date(netting_groups(swap(instrument_id="P-6", **terms), market), "fixed_payer")
        parts: dict[date, D] = {}
        for m in (1, 2, 3):
            piece = swap(instrument_id=f"P-6-{m}", **terms, effective_date=date(2027, m, 1), termination_date=jan_to(m))
            parts.update(by_date(netting_groups(piece, market), "fixed_payer"))
        assert whole == parts

    @PROPERTY
    @given(a=cents, b=cents, spread=st.integers(min_value=-500, max_value=500).map(lambda c: D(c) / 100),
           fixed=positive_cents, qty=volumes)
    def test_a_basis_swap_is_two_opposite_fixed_floating_swaps(self, a, b, spread, fixed, qty) -> None:
        crude = CommodityReference(commodity_id="CRUDE")
        first = BenchmarkReference(benchmark_id="SYN.A", currency="USD", unit="bbl", commodity_id="CRUDE")
        second = BenchmarkReference(benchmark_id="SYN.B", currency="USD", unit="bbl", commodity_id="CRUDE")
        market = LegInputs(fixings={"SYN.A": dict.fromkeys(month(1), a), "SYN.B": dict.fromkeys(month(1), b)})
        basis = basis_swap(instrument_id="P-7", **DATES, termination_date=jan_to(1), commodity=crude,
                           first_benchmark=first, second_benchmark=second, currency="USD", schedule=MONTHLY,
                           quantity=str(qty), unit="bbl", spread=str(spread), common_pricing="common_pricing")
        x = str(next(leg.payer for leg in basis.legs if str(leg.leg_id) == "FIRST"))
        # x pays A + spread and receives B; the same as floating payer on A against K and
        # fixed payer at K + spread against B.
        on_a = swap(instrument_id="P-7A", termination_date=jan_to(1), commodity=crude, benchmark=first,
                    fixed_price=str(fixed), quantity=str(qty))
        on_b = swap(instrument_id="P-7B", termination_date=jan_to(1), commodity=crude, benchmark=second,
                    fixed_price=str(fixed + spread), quantity=str(qty))
        pair = (received(netting_groups(on_a, market), "floating_payer")
                + received(netting_groups(on_b, market), "fixed_payer"))
        assert received(netting_groups(basis, market), x) == pair


def exact_average(fixings, weights) -> Fraction:
    """The weighted average as an exact rational number."""
    total = sum(Fraction(weights[d]) for d in fixings)
    return sum(Fraction(weights[d]) * Fraction(p) for d, p in fixings.items()) / total


def correctly_rounded(value: Fraction) -> D:
    """A rational value rounded once to the decimal context (Decimal division is correctly rounded)."""
    return D(value.numerator) / D(value.denominator)


class TestAverages:
    @PROPERTY
    @given(prices=st.lists(cents, min_size=1, max_size=20), shift=cents)
    def test_adding_a_constant_to_every_fixing_shifts_the_average_by_it(self, prices, shift) -> None:
        days = month(1)[:len(prices)]
        weights = {d: D(i + 1) for i, d in enumerate(days)}
        for kwargs, w in (({}, dict.fromkeys(days, 1)), ({"basis": "volume", "weights": weights}, weights)):
            fixings = dict(zip(days, prices, strict=True))
            moved_fixings = {d: p + shift for d, p in fixings.items()}
            exact = exact_average(fixings, w)
            exact_moved = exact_average(moved_fixings, w)
            # The rational averages shift by exactly the constant ...
            assert exact_moved - exact == Fraction(shift)
            # ... and each computed average is that rational value, correctly rounded once (no drift).
            assert weighted_average(fixings, **kwargs) == correctly_rounded(exact)
            assert weighted_average(moved_fixings, **kwargs) == correctly_rounded(exact_moved)

    @PROPERTY
    @given(prices=st.lists(cents, min_size=2, max_size=20), data=st.data())
    def test_fixing_order_does_not_change_an_average(self, prices, data) -> None:
        days = month(1)[:len(prices)]
        shuffled = data.draw(st.permutations(prices))
        assert weighted_average(dict(zip(days, prices, strict=True))) == weighted_average(
            dict(zip(days, shuffled, strict=True)))
        assert weighted_average(dict(reversed(list(zip(days, prices, strict=True))))) == weighted_average(
            dict(zip(days, prices, strict=True)))


class TestLifecycle:
    @PROPERTY
    @given(twentieths=st.integers(min_value=1, max_value=19), effective=st.integers(min_value=2, max_value=12))
    def test_partial_termination_plus_the_remaining_swap_preserves_volume(self, twentieths, effective) -> None:
        h = history_for()
        fraction = D(twentieths) / 20
        out = terminate_partially(h, statuses(h, as_of=date(2026, 12, 15)), fraction=str(fraction),
                                  effective_date=date(2027, effective, 1), recorded_at=at(1, 2),
                                  amendment_id="PT", termination_amount=None)
        for leg in ("FIXED", "FLOATING"):
            before = h.instrument.periods(leg)
            after = out.history.instrument.periods(leg)
            for old, new in zip(before, after, strict=True):
                ended = old.quantity - new.quantity
                if old.accrual_start < date(2027, effective, 1):
                    assert ended == 0
                else:
                    assert ended == old.quantity * fraction and new.quantity + ended == old.quantity

    @PROPERTY
    @given(price=positive_cents, effective=st.integers(min_value=2, max_value=12))
    def test_amending_future_periods_never_changes_a_paid_period(self, price, effective) -> None:
        h = history_for()
        market = SwapResolutionInputs(market=inputs({1: D(78)})).market
        paid = [pay(h, "FIXED", 0, "800000", date(2027, 2, 5)), pay(h, "FLOATING", 0, "780000", date(2027, 2, 5))]
        st_ = statuses(h, market, as_of=date(2027, 2, 10), payments=paid)
        h2 = amend_price(h, st_, leg_id="FIXED", new_price=str(price), effective_date=date(2027, effective, 1),
                         recorded_at=at(2, 10), amendment_id="PX")
        jan = [s for s in h2.determine(market, as_of=date(2027, 2, 10), payments=paid)
               if str(s.period_id).endswith(":000")]
        old = [s for s in st_ if str(s.period_id).endswith(":000")]
        assert [(s.leg_id, s.amount, s.payment_state) for s in jan] == [(s.leg_id, s.amount, s.payment_state)
                                                                        for s in old]
        assert h2.instrument.periods("FIXED")[0] == h.instrument.periods("FIXED")[0]


def published(days, value, received_on=None, version=1) -> list[PublishedFixing]:
    return [PublishedFixing(benchmark_id="SYN.DATED", day=d, value=value, version=version,
                            published_at=datetime.combine(d, time(16), UTC),
                            received_at=datetime.combine(received_on or d, time(17), UTC)) for d in days]


class TestCutoffAndDeterminism:
    @PROPERTY
    @given(jan=cents, late=cents, revised=cents)
    def test_information_after_the_cutoff_changes_nothing(self, jan, late, revised) -> None:
        s = swap(instrument_id="P-CUT")
        cutoff = datetime(2027, 2, 10, 12, tzinfo=UTC)
        context = SwapContext(as_of=cutoff)
        known = published(month(1), jan)
        later = (published([d for d in month(2) if d >= date(2027, 2, 10)], late)  # received after the cutoff
                 + published(month(1)[:3], revised, received_on=date(2027, 2, 11), version=2))
        base = resolve_swap(s, context, SwapResolutionInputs(published=known))
        more = resolve_swap(s, context, SwapResolutionInputs(published=known + later))
        assert [(p.leg_id, p.period_id, p.gross_amount, p.missing_fixings) for p in more.periods] == [
            (p.leg_id, p.period_id, p.gross_amount, p.missing_fixings) for p in base.periods]
        assert more.payable_groups == base.payable_groups and more.cashflows == base.cashflows

    @PROPERTY
    @given(prices=st.lists(cents, min_size=3, max_size=3), day=st.integers(min_value=1, max_value=28))
    def test_repeating_a_resolution_gives_the_same_result(self, prices, day) -> None:
        s = swap(instrument_id="P-REP")
        context = SwapContext(as_of=datetime(2027, 3, day, 18, tzinfo=UTC))
        market = SwapResolutionInputs(market=inputs(dict(zip((1, 2, 3), prices, strict=True))))
        first, second = resolve_swap(s, context, market), resolve_swap(s, context, replace(market))
        assert first == second
