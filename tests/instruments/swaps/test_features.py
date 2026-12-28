"""Swap features applied through resolution: bounds, participation, extension, cancellation and volume rights."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from commodex.instruments.swaps.context import SwapContext
from commodex.instruments.swaps.enums import FeatureKind
from commodex.instruments.swaps.exceptions import InvalidSwapFeatureError
from commodex.instruments.swaps.features import FeatureElection
from commodex.instruments.swaps.features.bounds import PriceBounds
from commodex.instruments.swaps.features.extension import extended_termination
from commodex.instruments.swaps.features.participation import Participation
from commodex.instruments.swaps.resolution import SwapResolutionInputs, resolve_swap
from commodex.instruments.swaps.results.diagnostics import ComponentStatus
from commodex.instruments.swaps.terms import SwapFeature

sys.path.insert(0, str(Path(__file__).parent))

from test_scenarios import at, fixings, trade
from test_settlement import swap

PRICES = {1: "78", 2: "66", 3: "71"}
LONDON = {"notice_timezone": "Europe/London"}


def _two_step():
    from commodex.instruments.swaps.legs.fixed import FixedPriceSchedule, PriceStep

    return FixedPriceSchedule(kind="stepped", steps=(PriceStep(effective_from=date(2027, 1, 1), price=D(70)),
                                                    PriceStep(effective_from=date(2027, 2, 1), price=D(72))))


def floating(resolved) -> dict[int, D]:
    return {p.accrual_start.month: p.average for p in resolved.leg_periods("FLOATING")}


def months(resolved, leg: str = "FLOATING") -> list[int]:
    return [p.accrual_start.month for p in resolved.leg_periods(leg)]


def with_elections(prices, *elections) -> SwapResolutionInputs:
    from dataclasses import replace

    return replace(fixings(prices), elections=elections)


class TestBounds:
    def test_a_collar_caps_and_floors_the_period_price_and_records_the_hit(self) -> None:
        collar = SwapFeature(feature_id="COLLAR", kind=FeatureKind.BOUNDED, leg_ids=("FLOATING",),
                             terms={"cap": "75", "floor": "68"})
        resolved = resolve_swap(trade(swap(instrument_id="FT-B1", features=(collar,))),
                                SwapContext(as_of=at(4, 30)), fixings(PRICES))
        assert floating(resolved) == {1: D(75), 2: D(68), 3: D(71)}
        records = {p.accrual_start.month: p.amount.components for p in resolved.leg_periods("FLOATING")}
        assert records[1]["price_before_features"] == "78" and records[1]["features_hit"] == "COLLAR:cap"
        assert records[2]["features_hit"] == "COLLAR:floor" and records[3]["features_hit"] == ""
        assert [p.gross_amount for p in resolved.leg_periods("FLOATING")] == [D("750000.00"), D("680000.00"),
                                                                              D("710000.00")]

    def test_bounds_may_be_negative_but_a_cap_is_never_below_the_floor(self) -> None:
        assert PriceBounds(feature_id="F", floor="-5").apply(D(-12)) == (D(-5), "floor")
        assert PriceBounds(feature_id="F", cap="-1").apply(D(-3)) == (D(-3), None)
        with pytest.raises(InvalidSwapFeatureError, match="below the floor"):
            SwapFeature(feature_id="BAD", kind=FeatureKind.BOUNDED, terms={"cap": "60", "floor": "70"})

    def test_a_bound_on_a_fixed_leg_is_refused_when_the_swap_is_built(self) -> None:
        cap = SwapFeature(feature_id="CAP", kind=FeatureKind.BOUNDED, leg_ids=("FIXED",), terms={"cap": "75"})
        with pytest.raises(InvalidSwapFeatureError, match="floating or formula"):
            swap(instrument_id="FT-B2", features=(cap,))


class TestParticipation:
    def test_a_one_sided_participation_shares_only_moves_below_the_swaps_fixed_price(self) -> None:
        share = SwapFeature(feature_id="PART", kind=FeatureKind.PARTICIPATION,
                            terms={"participation_rate": "0.5", "side": "below", "reference_price": "fixed_price"})
        resolved = resolve_swap(trade(swap(instrument_id="FT-P1", features=(share,))),
                                SwapContext(as_of=at(4, 30)), fixings(PRICES))
        # Above 70 the hedge is whole; below it the leg takes half the move: 70 + 0.5 x (66 - 70) = 68.
        assert floating(resolved) == {1: D(78), 2: D(68), 3: D(71)}
        (note,) = [d for d in resolved.diagnostics if d.code == "feature_applied"]
        assert "around the swap's fixed price 70" in note.message

    def test_a_two_sided_participation_with_a_stated_reference_is_linear(self) -> None:
        share = SwapFeature(feature_id="PART", kind=FeatureKind.PARTICIPATION,
                            terms={"participation_rate": "0.5", "reference_price": "72"})
        resolved = resolve_swap(trade(swap(instrument_id="FT-P2", features=(share,))),
                                SwapContext(as_of=at(4, 30)), fixings(PRICES))
        assert floating(resolved) == {1: D(75), 2: D(69), 3: D("71.5")}

    def test_the_reference_is_always_stated_never_inferred(self) -> None:
        with pytest.raises(InvalidSwapFeatureError, match="states its reference_price"):
            Participation(feature_id="P", rate="0.5", reference=None, side="below")
        with pytest.raises(InvalidSwapFeatureError, match="states its reference_price"):
            SwapFeature(feature_id="P", kind=FeatureKind.PARTICIPATION, terms={"participation_rate": "0.5"})
        on_basis = SwapFeature(feature_id="P", kind=FeatureKind.PARTICIPATION, leg_ids=("FLOATING",),
                               terms={"participation_rate": "0.5", "reference_price": "fixed_price"})
        from test_settlement import eur_floating_swap

        with pytest.raises(InvalidSwapFeatureError, match="exactly one fixed price"):
            from dataclasses import replace

            replace(eur_floating_swap(), features=(on_basis,),
                    legs=tuple(replace(leg, price_rule=replace(leg.price_rule, fixed_price=None,
                                                               fixed_schedule=_two_step()))
                               if str(leg.leg_id) == "FIXED" else leg for leg in eur_floating_swap().legs))
        whole = Participation(feature_id="P", rate="0.5", reference="0")  # a share of the whole price
        assert whole.apply(D(80)) == (D(40), "participation")
        with pytest.raises(InvalidSwapFeatureError, match="side is one of"):
            SwapFeature(feature_id="P", kind=FeatureKind.PARTICIPATION,
                        terms={"participation_rate": "0.5", "side": "sideways"})


class TestExtension:
    RIGHT = SwapFeature(feature_id="EXT", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                        terms={"extension_date": "2027-03-31", "notice_days": 10,
                               "extended_termination": "2027-06-30", "notice_timezone": "Europe/London"})

    def test_an_accepted_extension_adds_periods_and_leaves_earlier_ones_alone(self) -> None:
        s = swap(instrument_id="FT-E1", features=(self.RIGHT,))
        prices = {**PRICES, 4: "74", 5: "75", 6: "76"}
        extend = FeatureElection(feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 15), decision="extend")
        extended = resolve_swap(trade(s), SwapContext(as_of=at(7, 31)), with_elections(prices, extend))
        assert months(extended) == months(extended, "FIXED") == [1, 2, 3, 4, 5, 6]
        assert floating(extended) == {1: D(78), 2: D(66), 3: D(71), 4: D(74), 5: D(75), 6: D(76)}
        assert extended.components["elections"] is ComponentStatus.RESOLVED
        declined = resolve_swap(trade(s), SwapContext(as_of=at(7, 31)), with_elections(prices, FeatureElection(
            feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 15), decision="decline")))
        lapsed = resolve_swap(trade(s), SwapContext(as_of=at(7, 31)), fixings(prices))
        assert months(declined) == months(lapsed) == [1, 2, 3]

    def test_the_new_termination_is_stated_or_counted_in_whole_months(self) -> None:
        def right(**terms):
            return SwapFeature(feature_id="E", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                               terms={"extension_date": "2027-03-31", **terms})

        assert extended_termination(right(extension_months=3), date(2027, 3, 31)) == date(2027, 6, 30)
        assert extended_termination(right(extension_months=3), date(2027, 2, 28)) == date(2027, 5, 31)  # month end
        assert extended_termination(right(extension_months=1), date(2027, 1, 15)) == date(2027, 2, 15)
        with pytest.raises(InvalidSwapFeatureError, match="its new termination date is known"):
            right()
        with pytest.raises(InvalidSwapFeatureError, match="not both"):
            right(extension_months=3, extended_termination="2027-06-30")


class TestCancellation:
    def right(self, *dates: str, **terms) -> SwapFeature:
        return SwapFeature(feature_id="CXL", kind=FeatureKind.CANCELLABLE, holder="floating_payer",
                           terms={"exercise_dates": list(dates), "notice_days": 5, **LONDON, **terms})

    def cancel(self, day: str, made_at: datetime) -> FeatureElection:
        return FeatureElection(feature_id="CXL", decided_by="floating_payer", made_at=made_at, decision="cancel",
                               details={"exercise_date": day})

    def test_periods_from_the_exercise_date_are_cancelled(self) -> None:
        s = swap(instrument_id="FT-C1", features=(self.right("2027-02-01", "2027-03-01"),))
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)),
                                with_elections(PRICES, self.cancel("2027-03-01", at(2, 20))))
        assert months(resolved) == months(resolved, "FIXED") == [1, 2]
        assert len(resolved.payable_groups) == 2

    def test_a_period_running_on_the_exercise_date_completes(self) -> None:
        s = swap(instrument_id="FT-C2", features=(self.right("2027-02-15", running_period="complete"),))
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)),
                                with_elections(PRICES, self.cancel("2027-02-15", at(2, 1))))
        assert months(resolved) == [1, 2]
        assert floating(resolved)[2] == D(66)  # February is priced in full
        assert resolved.leg_periods("FIXED")[1].quantity == D(10000)

    def test_a_period_running_on_the_exercise_date_can_be_cut_short_by_a_stub(self) -> None:
        s = swap(instrument_id="FT-C4", features=(self.right("2027-02-15", running_period="stub"),))
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)),
                                with_elections(PRICES, self.cancel("2027-02-15", at(2, 1))))
        february = resolved.leg_periods("FLOATING")[1]
        assert (february.accrual_start, february.accrual_end) == (date(2027, 2, 1), date(2027, 2, 14))

    def test_an_exercise_date_inside_a_period_must_say_what_happens_to_it(self) -> None:
        with pytest.raises(InvalidSwapFeatureError, match="falls inside .*state running_period"):
            swap(instrument_id="FT-C5", features=(self.right("2027-02-15"),))
        with pytest.raises(InvalidSwapFeatureError, match="running_period is one of"):
            self.right("2027-02-15", running_period="maybe")

    def test_cancelling_before_the_first_period_is_refused_and_left_unresolved(self) -> None:
        s = swap(instrument_id="FT-C3", features=(self.right("2027-01-01"),))
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)), with_elections(
            PRICES, self.cancel("2027-01-01", datetime(2026, 12, 20, tzinfo=UTC))))
        assert "election_not_applied" in [d.code for d in resolved.diagnostics]
        assert resolved.components["elections"] is ComponentStatus.PARTIAL


class TestVolumeRights:
    RIGHT = SwapFeature(feature_id="VOL", kind=FeatureKind.VOLUME_RIGHTS, holder="floating_payer",
                        terms={"minimum": "8000", "maximum": "12000", "notice_deadline": "2027-01-25",
                               "notice_timezone": "UTC"})

    def quantities(self, resolved, leg: str) -> list[D]:
        return [p.quantity for p in resolved.leg_periods(leg)]

    def test_an_elected_volume_applies_from_the_next_period_on_every_leg(self) -> None:
        s = swap(instrument_id="FT-V1", features=(self.RIGHT,))
        more = FeatureElection(feature_id="VOL", decided_by="floating_payer", made_at=at(1, 20),
                               decision="quantity", details={"quantity": "12000"})
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)), with_elections(PRICES, more))
        assert self.quantities(resolved, "FIXED") == self.quantities(resolved, "FLOATING") == [
            D(10000), D(12000), D(12000)]
        assert [p.gross_amount for p in resolved.leg_periods("FIXED")] == [D("700000.00"), D("840000.00"),
                                                                           D("840000.00")]

    def test_an_elected_volume_can_start_from_a_stated_date(self) -> None:
        s = swap(instrument_id="FT-V2", features=(self.RIGHT,))
        later = FeatureElection(feature_id="VOL", decided_by="floating_payer", made_at=at(1, 20),
                                decision="quantity", details={"quantity": "8000", "effective_from": "2027-03-01"})
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)), with_elections(PRICES, later))
        assert self.quantities(resolved, "FLOATING") == [D(10000), D(10000), D(8000)]

    def test_an_out_of_range_volume_is_refused_and_the_contracted_volume_stays(self) -> None:
        s = swap(instrument_id="FT-V3", features=(self.RIGHT,))
        too_much = FeatureElection(feature_id="VOL", decided_by="floating_payer", made_at=at(1, 20),
                                   decision="quantity", details={"quantity": "15000"})
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)), with_elections(PRICES, too_much))
        assert self.quantities(resolved, "FLOATING") == [D(10000)] * 3
        assert "election_refused" in [d.code for d in resolved.diagnostics]


class TestFeaturesUnderAmendments:
    def test_an_extension_applies_to_every_version_of_an_amended_swap(self) -> None:
        from commodex.instruments.swaps.lifecycle import SwapVersionHistory
        from commodex.instruments.swaps.lifecycle.amendments import amend_price

        right = SwapFeature(feature_id="EXT", kind=FeatureKind.EXTENDIBLE, holder="fixed_payer",
                            terms={**TestExtension.RIGHT.terms, "extension_basis": "same_terms"})
        s = swap(instrument_id="FT-H1", features=(right,))
        h = SwapVersionHistory.start(s, recorded_at=datetime(2026, 12, 1, tzinfo=UTC), trade=trade(s))
        h2 = amend_price(h, h.determine(None, as_of=date(2026, 12, 15)), leg_id="FIXED", new_price="72",
                         effective_date=date(2027, 3, 1), recorded_at=at(1, 10), amendment_id="PX-1")
        extend = FeatureElection(feature_id="EXT", decided_by="fixed_payer", made_at=at(3, 15), decision="extend")
        prices = {**PRICES, 4: "74", 5: "75", 6: "76"}
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(7, 31)),
                                SwapResolutionInputs(history=h2, market=fixings(prices).market, elections=(extend,)))
        fixed = {p.accrual_start.month: p.average for p in resolved.leg_periods("FIXED")}
        # January and February keep 70; the amendment's 72 runs on into the extended months.
        assert fixed == {1: D(70), 2: D(70), 3: D(72), 4: D(72), 5: D(72), 6: D(72)}


class TestPerPeriodTermsFollowTheNewPeriods:
    def test_a_cancelled_amortising_swap_drops_the_volumes_of_cancelled_periods(self) -> None:
        from test_settlement import MONTHLY

        from commodex.instruments.swaps.quantities.schedules import amortising_quantity

        volumes = amortising_quantity(MONTHLY, date(2027, 1, 1), date(2027, 3, 31), unit="bbl", initial="10000",
                                      step="-1000")
        s = swap(instrument_id="FT-S1", quantity_rule=volumes, quantity=None,
                 features=(TestCancellation().right("2027-03-01"),))
        resolved = resolve_swap(trade(s), SwapContext(as_of=at(4, 30)), with_elections(
            PRICES, TestCancellation().cancel("2027-03-01", at(2, 20))))
        assert [p.quantity for p in resolved.leg_periods("FIXED")] == [D(10000), D(9000)]

    def test_an_extension_prices_added_periods_at_the_stated_extension_price(self) -> None:
        from commodex.instruments.swaps.features.extension import move_termination
        from commodex.instruments.swaps.legs.fixed import (
            FixedPriceSchedule,
            PeriodPrice,
            fixed_rule,
        )

        s = swap(instrument_id="FT-S2")
        fixed = next(leg for leg in s.legs if str(leg.leg_id) == "FIXED")
        schedule = FixedPriceSchedule(kind="per_period", period_prices=tuple(
            PeriodPrice(period_start=date(2027, m, 1), price=D(70 + m)) for m in (1, 2, 3)))
        from dataclasses import replace

        priced = replace(s, legs=tuple(replace(leg, price_rule=fixed_rule(currency="USD", schedule=schedule,
                                                                          unit="bbl"))
                                       if leg is fixed else leg for leg in s.legs))
        stated, notes = move_termination(priced, date(2027, 5, 31), extension_price="80")
        with pytest.raises(InvalidSwapFeatureError, match="extension_basis 'same_terms'"):
            move_termination(priced, date(2027, 5, 31))
        assumed, assumed_notes = move_termination(priced, date(2027, 5, 31), extension_basis="same_terms")
        price = {str(leg.leg_id): leg.price_rule for leg in stated.legs}["FIXED"].fixed_schedule.price_for
        same = {str(leg.leg_id): leg.price_rule for leg in assumed.legs}["FIXED"].fixed_schedule.price_for
        assert [price(date(2027, m, 1)) for m in range(1, 6)] == [D(71), D(72), D(73), D(80), D(80)]
        assert [same(date(2027, m, 1)) for m in (4, 5)] == [D(73), D(73)]
        assert notes == () and "on the same terms, at its last fixed price 73" in assumed_notes[0]
        shorter, _ = move_termination(priced, date(2027, 1, 31))
        assert len({str(leg.leg_id): leg for leg in shorter.legs}["FIXED"].price_rule.fixed_schedule.period_prices) == 1


def test_contractual_dependencies_list_benchmarks_conversions_and_agreements_once() -> None:
    from test_settlement import eur_floating_swap

    from commodex.instruments.swaps.dependencies import (
        contractual_dependencies,
        swap_dependencies,
    )

    deps = contractual_dependencies(eur_floating_swap())
    by_id = {d.dependency_id: d for d in deps}
    assert "benchmark:SYN.DATED" in by_id and "specification:SYNTHETIC.SWAP" in by_id
    assert by_id["fx:EUR/USD"].required is False  # a quanto rate is fixed in the contract
    assert len(by_id) == len(deps)
    assert isinstance(swap_dependencies(swap()), tuple)
