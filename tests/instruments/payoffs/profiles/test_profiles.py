"""Payoff profiles: exact values across a driver, verified shapes and what follows from them."""

from __future__ import annotations

from decimal import Decimal as D
from fractions import Fraction

import pytest

from commodex.instruments.payoffs import PayoffDefinition, VanillaPayoff
from commodex.instruments.payoffs import profiles as pr
from commodex.instruments.payoffs.digital import BinaryCallPayoff
from commodex.instruments.payoffs.expressions.variables import ObservableValue
from commodex.instruments.payoffs.linear.forward import ForwardPayoff
from commodex.instruments.payoffs.strategies import CollarPayoff
from commodex.instruments.payoffs.types import PayoffExpression


def call(strike=70, quantity=1000):
    return VanillaPayoff(right="call", strike=strike, quantity=quantity, currency="USD")


def put(strike=70, quantity=1000):
    return VanillaPayoff(right="put", strike=strike, quantity=quantity, currency="USD")


def collar():
    return CollarPayoff(payoff_id="collar", currency="USD", reference_price_key="px", floor_strike=D(60),
                        cap_strike=D(80), quantity=D(1000))


def custom(root, payoff_id="custom"):
    return PayoffDefinition(payoff_id=payoff_id, payoff_type="custom", currency="USD", linearity="non_linear",
                            expression=PayoffExpression(expression_id=payoff_id, root=root))


class TestBuilding:
    def test_call_profile_is_exact_and_samples_the_strike(self) -> None:
        profile = pr.build_profile(call(strike=D("72.5")), lower=0, upper=150, steps=6)
        assert D("72.5") in profile.xs and profile.breakpoints == (D("72.5"),)
        assert profile.is_piecewise_linear and profile.currency == "USD"
        assert profile.value_at(100) == D(27500)
        assert profile.value_at(D("72.5")) == 0 and profile.value_at(D("101.25")) == D(28750)  # between points

    def test_missing_inputs_stay_unresolved(self) -> None:
        spread = ObservableValue("near") - ObservableValue("far")
        payoff = custom(spread * D(1000), "spread")
        open_far = pr.build_profile(payoff, axis="near", lower=50, upper=90, steps=4)
        assert not open_far.is_complete and all(p.missing == ("far",) for p in open_far.points)
        assert {s.shape for s in open_far.segments} == {pr.SegmentShape.GAP}
        held = pr.build_profile(payoff, axis="near", lower=50, upper=90, steps=4, held={"far": D(70)})
        assert held.is_complete and held.value_at(80) == D(10000) and held.held_inputs == ("far",)

    def test_inputs_are_exact_and_bounded(self) -> None:
        with pytest.raises(pr.PayoffProfileError, match="exact"):
            pr.build_profile(call(), lower=0.0, upper=100)
        with pytest.raises(pr.PayoffProfileError, match="below the px minimum"):
            pr.build_profile(collar(), lower=-10, upper=100)
        negative = pr.ProfileAxis(key="px", minimum=None)  # e.g. power prices
        assert pr.build_profile(collar(), axis=negative, lower=-20, upper=100, steps=4).value_at(-20) == D(80000)
        with pytest.raises(pr.PayoffProfileError, match="cannot also be held"):
            pr.build_profile(collar(), lower=0, upper=100, held={"px": D(1)})


class TestShapes:
    def test_hidden_kinks_are_found_by_midpoint_checks(self) -> None:
        # No breakpoints supplied, so the strike between grid points must be found by refinement.
        profile = pr.build_profile(call(strike=D(73)), lower=0, upper=160, steps=5, breakpoints=())
        assert D(73) not in profile.breakpoints
        summary = pr.analyse_profile(profile)
        assert summary.kinks == (D(73),) and summary.piecewise_linear  # located exactly, not approximated
        assert summary.maximum_loss == 0 and summary.right_tail is pr.TailBehaviour.RISING

    def test_digital_payoffs_report_a_jump(self) -> None:
        binary = BinaryCallPayoff(payoff_id="bin", currency="USD", reference_price_key="px", strike_price=D(50),
                                  payout_amount=D(1000))
        summary = pr.analyse_profile(pr.build_profile(binary, lower=0, upper=100, steps=4, breakpoints=()))
        assert len(summary.jumps) == 1 and summary.jumps[0][0] <= 50 < summary.jumps[0][1]  # pays above 50 only
        assert summary.maximum_gain is None  # a jump makes the extremes uncertain

    def test_curved_payoffs_are_flagged(self) -> None:
        x = ObservableValue("px")
        profile = pr.build_profile(custom(x * x), axis="px", lower=0, upper=10, steps=2, max_depth=3)
        summary = pr.analyse_profile(profile)
        assert summary.curved and not summary.piecewise_linear and summary.right_tail is pr.TailBehaviour.UNKNOWN


class TestAnalysis:
    def test_call_and_put(self) -> None:
        long_call = pr.analyse_profile(pr.build_profile(call(), lower=40, upper=120, steps=8))
        assert long_call.right_tail is pr.TailBehaviour.RISING and long_call.unbounded_gain
        assert long_call.maximum_gain is None and long_call.maximum_loss == 0 and long_call.kinks == (D(70),)
        long_put = pr.analyse_profile(pr.build_profile(put(), lower=40, upper=120, steps=8))
        # The price cannot fall below zero, so the put's gain is bounded at strike x quantity.
        assert long_put.left_tail is pr.TailBehaviour.BOUNDED_BY_AXIS and long_put.maximum_gain == D(70000)

    def test_collar_extremes_and_tails(self) -> None:
        summary = pr.analyse_profile(pr.build_profile(collar(), lower=40, upper=100, steps=6))
        assert summary.kinks == (D(60), D(80)) and summary.maximum_gain == D(60000)
        assert summary.right_tail is pr.TailBehaviour.FALLING and summary.unbounded_loss
        assert summary.maximum_loss is None and summary.range_minimum == (D(-20000), D(100))

    def test_breakevens_are_exact(self) -> None:
        forward = ForwardPayoff(payoff_id="fwd", currency="USD", reference_price_key="px", contract_price=D(70),
                                quantity=D(3)) if "contract_price" in ForwardPayoff.__dataclass_fields__ else None
        x = ObservableValue("px")
        payoff = forward or custom((x - D(70)) * D(3), "fwd")
        summary = pr.analyse_profile(pr.build_profile(payoff, axis="px", lower=0, upper=100, steps=3))
        (point,) = summary.breakevens
        assert point.exact == Fraction(70) and point.direction == "rising"
        thirds = custom(x * D(3) - D(100), "thirds")
        (third,) = pr.breakevens(pr.build_profile(thirds, axis="px", lower=0, upper=100, steps=2))
        assert third.exact == Fraction(100, 3)  # kept exactly even though the decimal does not terminate


class TestCombination:
    def test_exposure_plus_hedge(self) -> None:
        x = ObservableValue("settlement_price")
        short_physical = pr.build_profile(custom((D(70) - x) * D(1000), "short"), axis="settlement_price",
                                          lower=0, upper=140, steps=4)
        hedge = pr.build_profile(call(), lower=0, upper=140, steps=4)
        hedged = pr.hedged_profile(short_physical, hedge)
        summary = pr.analyse_profile(hedged)
        # Short exposure plus a long call: the loss above the strike is capped, the gain below is kept.
        assert summary.right_tail is pr.TailBehaviour.FLAT and summary.maximum_loss == 0
        assert summary.maximum_gain == D(70000) and hedged.value_at(D(105)) == 0

    def test_points_not_sampled_come_from_verified_segments(self) -> None:
        a = pr.build_profile(call(), lower=0, upper=100, steps=4)
        b = pr.build_profile(put(), lower=0, upper=100, steps=5)
        straddle = pr.combine_profiles((a, b), payoff_id="straddle")
        assert set(a.xs) | set(b.xs) == set(straddle.xs)
        assert straddle.value_at(40) == D(30000) and straddle.value_at(90) == D(20000)
        assert pr.scale_profile(straddle, -1).value_at(90) == D(-20000)
        assert pr.profile_difference(straddle, a).value_at(40) == D(30000)

    def test_incompatible_profiles_are_rejected(self) -> None:
        euro = pr.build_profile(VanillaPayoff(right="call", strike=70, quantity=1, currency="EUR"),
                                lower=0, upper=100, steps=2)
        with pytest.raises(pr.PayoffProfileError, match="different currencies"):
            pr.combine_profiles((euro, pr.build_profile(call(), lower=0, upper=100, steps=2)))
        with pytest.raises(pr.PayoffProfileError, match="different inputs"):
            pr.combine_profiles((euro, pr.build_profile(collar(), lower=0, upper=100, steps=2)))


class TestSurfacesAndExport:
    def test_spread_surface(self) -> None:
        spread = custom((ObservableValue("near") - ObservableValue("far")) * D(10), "spread")
        surface = pr.build_surface(spread, x_axis="near", y_axis="far", x_values=(60, 70, 80), y_values=(65, 75))
        assert surface.value(80, 65) == D(150) and surface.is_complete
        assert surface.extremes() == ((D(150), D(80), D(65)), (D(-150), D(60), D(75)))
        section = pr.surface_section(spread, vary="near", fix="far", at=75, lower=60, upper=90, steps=3)
        assert section.value_at(90) == D(150) and len(surface.to_rows()) == 6

    def test_rows_series_and_summary(self) -> None:
        profile = pr.build_profile(call(), lower=60, upper=80, steps=2)
        rows = pr.profile_to_rows(profile)
        assert rows[-1] == {"settlement_price": D(80), "value": D(10000), "status": "resolved", "currency": "USD",
                            "missing": ()}
        xs, values = pr.profile_series(profile)
        assert xs == (D(60), D(70), D(80)) and values[0] == 0
        assert pr.summary_to_dict(profile)["unbounded_gain"] is True
        _xs, values_np, mask = pr.profile_to_numpy(profile)
        assert values_np[-1] == D(10000) and not mask.any()
