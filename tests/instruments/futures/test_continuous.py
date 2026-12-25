"""Section 15: continuous price series."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D
from decimal import localcontext

import pytest

from commodex.core.calendar.rolling.types import (
    ContractSelectionSpec,
    RollStrategySpec,
    RollTriggerSpec,
    RollWindowSpec,
    WeightProfileSpec,
)
from commodex.instruments.base.protocols import InstrumentProtocol
from commodex.instruments.futures import FuturesMaturity
from commodex.instruments.futures import continuous as fcs
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures.exceptions import (
    FuturesError,
    InvalidFuturesPriceError,
)

from .test_expiry import BRENT, BRENT_PRODUCT, listed, utc

APRIL = listed(BRENT_PRODUCT, FuturesMaturity.monthly(2027, 4), FTD=date(2026, 1, 5), LTD=date(2027, 2, 26))
CONTRACTS = (BRENT, APRIL)
MAR, APR = str(BRENT.instrument_id), str(APRIL.instrument_id)
DAYS = [date(2027, 1, d) for d in (25, 26, 27, 28)]


def price(contract, day, value, *, received=None, source="SYNTHETIC", version=1):
    received = received or utc(2027, 1, day, 20)
    return fs.SettlementPrice(instrument_id=contract, session=date(2027, 1, day), price=D(value),
                              published_at=received, received_at=received, source=source, version=version)


BOOK = fs.SettlementPriceBook.of([
    price(MAR, 25, "69.00"), price(MAR, 26, "69.50"), price(MAR, 27, "70.00"), price(MAR, 28, "70.20"),
    price(APR, 25, "69.40"), price(APR, 26, "69.80"), price(APR, 27, "70.50"), price(APR, 28, "71.00")])


def definition(**kw):
    steps = kw.pop("window", 5)
    strategy = RollStrategySpec(strategy_id="LTD-2", trigger=RollTriggerSpec(
        trigger_type="contract_event", event_type="LTD", lead_time=timedelta(days=2)),
        window=RollWindowSpec(transfer_steps=steps), weight_profile=WeightProfileSpec(transfer_steps=steps))
    return fcs.ContinuousSeriesDefinition(series_id="BZ.C1", product_id="BZ", version="1",
                                          selection=kw.pop("selection", ContractSelectionSpec()),
                                          roll_strategy=strategy, **kw)


def build(defn=None, *, book=BOOK, days=DAYS, cutoff=None, **kw):
    return fcs.build_series(defn or definition(), CONTRACTS, days, book, known_at=cutoff or utc(2027, 1, 29),
                            built_at=utc(2027, 1, 29), **kw)


class TestDefinition:
    def test_the_series_is_not_an_instrument(self) -> None:
        series = build()
        assert not isinstance(series, InstrumentProtocol)
        assert not isinstance(series.definition, InstrumentProtocol)
        assert not hasattr(series, "instrument_id")

    def test_unsupported_and_inconsistent_definitions_are_refused(self) -> None:
        with pytest.raises(FuturesError, match="not supported"):
            definition(selection=ContractSelectionSpec(selection_type="same_season"))
        with pytest.raises(FuturesError, match="target maturity"):
            definition(weighting="constant_maturity",
                       selection=ContractSelectionSpec(selection_type="nearest_target_maturity"))
        with pytest.raises(FuturesError, match="not adjusted"):
            definition(weighting="constant_maturity", adjustment="difference", target_maturity_days=18,
                       selection=ContractSelectionSpec(selection_type="nearest_target_maturity"))


class TestAdjustment:
    def test_unadjusted_joins_raw_prices_and_finds_the_roll(self) -> None:
        series = build()
        assert [v.contracts for v in series.values] == [(MAR,), (MAR,), (APR,), (APR,)]
        assert [v.value for v in series.values] == [D("69.00"), D("69.50"), D("70.50"), D("71.00")]
        (roll,) = series.rolls
        assert roll.roll_date == date(2027, 1, 27) and roll.gap == D("0.50")
        assert series.value_on(date(2027, 1, 27)).roll_index == 1

    def test_backward_difference_adds_later_gaps_without_touching_the_roll_date_twice(self) -> None:
        series = build(definition(adjustment="difference"))
        # P_t = F_t + sum of g_k for rolls after t; the roll date takes the new contract unadjusted
        assert [v.value for v in series.values] == [D("69.50"), D("70.00"), D("70.50"), D("71.00")]
        first = series.values[0].components[0]
        assert first.raw_price == D("69.00") and first.addend == D("0.50") and first.segment == 0

    def test_old_contract_convention_measures_and_assigns_the_roll_date_to_the_old_contract(self) -> None:
        series = build(definition(adjustment="difference", roll_date="old_contract"))
        assert series.value_on(date(2027, 1, 27)).contracts == (MAR,)
        assert series.rolls[0].roll_date == date(2027, 1, 27)
        assert series.value_on(date(2027, 1, 27)).value == D("70.50")  # 70.00 + 0.50, once
        assert series.value_on(date(2027, 1, 28)).value == D("71.00")

    def test_ratio_and_forward_variants(self) -> None:
        ratio = build(definition(adjustment="ratio"))
        with localcontext() as ctx:  # the library works to 34 significant digits
            ctx.prec = 34
            r = D("70.50") / D("70.00")
            first, back = D("69.00") * r, D("70.50") / r
        assert ratio.values[0].value == first and ratio.values[3].value == D("71.00")
        forward = build(definition(adjustment="difference", direction="forward"))
        assert [v.value for v in forward.values] == [D("69.00"), D("69.50"), D("70.00"), D("70.50")]
        fwd_ratio = build(definition(adjustment="ratio", direction="forward"))
        assert fwd_ratio.values[0].value == D("69.00")
        assert fwd_ratio.values[2].value == back

    def test_ratio_is_refused_for_non_positive_roll_prices(self) -> None:
        negative = BOOK.add(price(MAR, 27, "-1.00", version=2, received=utc(2027, 1, 27, 21)))
        with pytest.raises(InvalidFuturesPriceError, match="choose difference or unadjusted"):
            build(definition(adjustment="ratio"), book=negative)
        assert build(definition(adjustment="difference"), book=negative).rolls[0].gap == D("71.50")

    def test_prices_from_different_settlements_leave_the_roll_unresolved(self) -> None:
        mixed = BOOK.add(price(APR, 27, "70.55", source="OTHER", version=2, received=utc(2027, 1, 27, 21)))
        series = build(definition(adjustment="difference"), book=mixed)
        assert series.rolls[0].status is fcs.RollStatus.UNRESOLVED and "different sources" in series.rolls[0].reason
        assert [v.status.value for v in series.values] == ["unresolved", "unresolved", "resolved", "resolved"]
        assert build(book=mixed).resolved  # unadjusted values do not depend on the roll


class TestPointInTime:
    def test_later_revisions_and_activity_are_invisible(self) -> None:
        revised = BOOK.add(price(APR, 28, "72.00", version=2, received=utc(2027, 2, 3)))
        assert build(book=revised).values[3].value == D("71.00")  # revision received after the cutoff
        assert build(book=revised, cutoff=utc(2027, 2, 4)).values[3].value == D("72.00")
        activity = [fcs.ActivityObservation(instrument_id=MAR, session=date(2027, 1, 24), known_at=utc(2027, 1, 24, 22),
                                            volume=900),
                    fcs.ActivityObservation(instrument_id=APR, session=date(2027, 1, 24), known_at=utc(2027, 1, 24, 22),
                                            volume=500),
                    fcs.ActivityObservation(instrument_id=APR, session=date(2027, 1, 25), known_at=utc(2027, 1, 30),
                                            volume=5000)]  # published after the cutoff
        liquid = definition(selection=ContractSelectionSpec(selection_type="highest_volume"))
        assert build(liquid, activity=activity, days=DAYS[:1]).values[0].contracts == (MAR,)
        assert build(liquid, activity=activity, days=DAYS[:1], cutoff=utc(2027, 1, 31)).values[0].contracts == (APR,)

    def test_backward_rebuild_rewrites_history_and_says_so(self) -> None:
        earlier = build(definition(adjustment="difference"), days=DAYS[:2], cutoff=utc(2027, 1, 26, 22))
        later = build(definition(adjustment="difference"))
        assert earlier.lineage.known_at == utc(2027, 1, 26, 22) and later.lineage.definition_key == "BZ.C1@1"
        changes = fcs.compare_builds(earlier, later)
        assert [(c.day, c.before, c.after, c.reason) for c in changes] == [
            (date(2027, 1, 25), D("69.00"), D("69.50"), "adjustment"),
            (date(2027, 1, 26), D("69.50"), D("70.00"), "adjustment")]
        assert earlier.lineage.fingerprint != later.lineage.fingerprint
        assert build(definition(adjustment="difference")).lineage.fingerprint == later.lineage.fingerprint


class TestWeightedAndConstantMaturity:
    def test_weighted_roll_blends_over_the_window(self) -> None:
        series = build(definition(weighting="weighted", window=2))
        weights = [[(c.instrument_id, c.weight) for c in v.components] for v in series.values]
        with localcontext() as ctx:
            ctx.prec = 34
            third, two_thirds = D(1) / D(3), D(2) / D(3)
            assert weights[0] == [(MAR, 1 - third), (APR, third)]
            assert weights[1] == [(MAR, 1 - two_thirds), (APR, two_thirds)]
            assert series.values[0].value == (1 - third) * D("69.00") + third * D("69.40")
        assert sum(w for _, w in weights[1]) == 1
        assert weights[2] == [(APR, D(1))]

    def test_constant_maturity_holds_the_target(self) -> None:
        cm = definition(weighting="constant_maturity", target_maturity_days=18,
                        selection=ContractSelectionSpec(selection_type="nearest_target_maturity"))
        series = build(cm, days=DAYS[:1])
        (value,) = series.values
        # 25 Jan: March has 4 days to last trade, April 32; 18 is halfway
        assert [(c.instrument_id, c.weight) for c in value.components] == [(MAR, D("0.5")), (APR, D("0.5"))]
        assert value.value == (D("69.00") + D("69.40")) / 2
        late = build(cm, days=[date(2027, 1, 28)])
        assert late.values[0].status is fcs.ValueStatus.RESOLVED  # 1 and 29 days still bracket 18


class TestReturns:
    def test_returns_hold_one_contract_and_ignore_the_roll_jump(self) -> None:
        series = build(definition(adjustment="difference"))
        diff = series.returns("difference")
        assert [(r.contracts, r.value) for r in diff] == [((MAR,), D("0.50")), ((MAR,), D("0.50")),
                                                          ((APR,), D("0.50"))]
        # the 26->27 period is March held from 69.50 to 70.00, not the 69.50 -> 70.50 jump into April
        unadjusted = build().returns("difference")
        assert [r.value for r in unadjusted] == [r.value for r in diff]  # adjustment never changes returns
        simple = series.returns()
        with localcontext() as ctx:
            ctx.prec = 34
            assert simple[0].value == D("0.50") / D("69.00")


class TestRecommendedChanges:
    def test_weighted_rolls_follow_the_calendar_weight_profile(self) -> None:
        strategy = RollStrategySpec(strategy_id="LTD-2", trigger=RollTriggerSpec(
            trigger_type="contract_event", event_type="LTD", lead_time=timedelta(days=2)),
            window=RollWindowSpec(transfer_steps=2),
            weight_profile=WeightProfileSpec(profile_type="custom", transfer_steps=2,
                                             custom_weights=(D(0), D("0.25"), D(1))))
        custom = fcs.ContinuousSeriesDefinition(series_id="BZ.W", product_id="BZ", version="1",
                                                selection=ContractSelectionSpec(), roll_strategy=strategy,
                                                weighting="weighted")
        assert fcs.blend_shares(custom) == (D("0.25"), D(1))
        weights = [[(c.instrument_id, c.weight) for c in v.components] for v in build(custom).values]
        assert weights[0] == [(MAR, D("0.75")), (APR, D("0.25"))]
        assert weights[1] == [(APR, D(1))]  # the custom profile completes on the last old day, as stated

    def test_constant_maturity_can_count_business_days_to_a_chosen_date(self) -> None:
        day = date(2027, 1, 25)
        assert fcs.days_to_maturity(BRENT, day) == 4
        assert fcs.days_to_maturity(BRENT, day, basis="business_days") == 4  # Tue to Fri
        assert fcs.days_to_maturity(APRIL, day, basis="business_days") == 24
        cm = definition(weighting="constant_maturity", target_maturity_days=14, maturity_basis="business_days",
                        selection=ContractSelectionSpec(selection_type="nearest_target_maturity"))
        (value,) = build(cm, days=[day]).values
        assert [(c.instrument_id, c.weight) for c in value.components] == [(MAR, D("0.5")), (APR, D("0.5"))]
        with pytest.raises(FuturesError, match="first_notice"):
            fcs.days_to_maturity(BRENT, day, anchor="first_notice")

    def test_lifecycles_recorded_after_the_cutoff_are_not_used(self) -> None:
        from dataclasses import replace

        from commodex.core.calendar.types import UTCTimestamp

        from .test_expiry import lifecycle

        earlier = replace(APRIL.lifecycle, recorded_as_of=UTCTimestamp(value=utc(2027, 1, 20)))
        later_events = lifecycle("BZ", "BZ-2027-04", {"FTD": date(2026, 1, 5), "LTD": date(2027, 2, 26),
                                                      "SUSP": date(2027, 1, 27)})
        later = replace(later_events, recorded_as_of=UTCTimestamp(value=utc(2027, 1, 30)))
        april_now = replace(APRIL, lifecycle=later)
        with pytest.raises(FuturesError, match="recorded after the cutoff"):
            fcs.build_series(definition(), (BRENT, april_now), DAYS, BOOK, known_at=utc(2027, 1, 29))
        then = fcs.build_series(definition(), (BRENT, april_now), DAYS, BOOK, known_at=utc(2027, 1, 29),
                                lifecycle_history={APR: [earlier]})
        assert then.resolved and then.values[2].contracts == (APR,)
        assert then.lineage.untimed_lifecycles == (MAR,)
        now = fcs.build_series(definition(), (BRENT, april_now), DAYS, BOOK, known_at=utc(2027, 2, 1),
                               lifecycle_history={APR: [earlier]})
        assert now.values[2].status is fcs.ValueStatus.UNRESOLVED  # suspended, and March already rolled out of

    def test_precision_is_part_of_the_definition(self) -> None:
        coarse = build(definition(adjustment="ratio", precision=20))
        assert len(coarse.rolls[0].ratio.as_tuple().digits) == 20
        with pytest.raises(FuturesError, match="precision"):
            definition(precision=8)

    def test_returning_to_an_earlier_contract_is_a_new_segment(self) -> None:
        strategy = RollStrategySpec(strategy_id="LTD-0", trigger=RollTriggerSpec(
            trigger_type="contract_event", event_type="LTD"))
        liquid = fcs.ContinuousSeriesDefinition(series_id="BZ.V", product_id="BZ", version="1",
                                                selection=ContractSelectionSpec(selection_type="highest_volume"),
                                                roll_strategy=strategy, adjustment="difference")
        volumes = {25: (900, 100), 26: (100, 900), 27: (900, 100), 28: (100, 900)}
        activity = [fcs.ActivityObservation(instrument_id=c, session=date(2027, 1, d), known_at=utc(2027, 1, d, 21),
                                            volume=v)
                    for d, pair in volumes.items() for c, v in zip((MAR, APR), pair)]
        series = build(liquid, activity=activity)
        assert [v.contracts[0] for v in series.values] == [MAR, APR, MAR, APR]
        assert [a.contract for a in series.adjustments] == [MAR, APR, MAR, APR]
        gaps = [r.gap for r in series.rolls]  # 26: +0.30, 27: -0.50, 28: +0.80
        assert gaps == [D("0.30"), D("-0.50"), D("0.80")]
        assert series.values[0].value == D("69.00") + sum(gaps)
        assert series.values[2].value == D("70.00") + D("0.80")
