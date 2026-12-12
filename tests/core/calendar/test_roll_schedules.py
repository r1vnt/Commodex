"""Independent synthetic examples verify rolling semantics, not index compliance."""

import itertools
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext

import pytest

from commodex.core.calendar import roll_schedules as r
from commodex.core.calendar.lifecycle.types import (
    ContractEvent,
    ContractLifecycle,
    ContractReference,
)
from commodex.core.calendar.rolling.strategies.constant_maturity import (
    calculate_constant_maturity_weights,
)
from commodex.core.calendar.types import (
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
    YearMonth,
)

D = Decimal


def stamp(day=4, hour=8, *, month=1, year=2027):
    return UTCTimestamp(datetime(year, month, day, hour, tzinfo=UTC))


def contract(identifier="OUT", month=3, *, maturity=None, deadline=None):
    reference = ContractReference(identifier, "SYNTHETIC.GRAIN", YearMonth(2027, month))
    event = ContractEvent(
        identifier,
        "LTT",
        0,
        deadline or stamp(15, 16),
        "required",
        "calculated",
        "synthetic.LTT",
        "1",
    )
    lifecycle = ContractLifecycle(
        reference,
        "1",
        (event,),
        (),
        "physical",
        stamp(),
        stamp(),
        "synthetic-registry",
        "complete",
    )
    return r.RollContract(
        reference,
        lifecycle,
        maturity or stamp(1, 0, month=month),
        listed_at=stamp(1, 0, month=12, year=2026),
        listing_known_at=stamp(1, 0, month=12, year=2026),
    )


def strategy(**kwargs):
    return r.RollStrategySpec(
        "SYNTHETIC.ROLL",
        trigger=r.RollTriggerSpec(event_type="LTT"),
        published_at=stamp(1, 0, month=12, year=2026),
        recorded_at=stamp(1, 0, month=12, year=2026),
        **kwargs,
    )


def execution(days=(4, 5, 6, 7, 8)):
    return IntervalSet(TimeInterval(stamp(day, 9), stamp(day, 16)) for day in days)


def plan(**options):
    source, target = contract(), contract("MAY", 5, deadline=stamp(15, 16, month=4))
    kwargs = {
        "as_of": stamp(),
        "trigger_at": stamp(),
        "timezone": "UTC",
        "require_verified": False,
        "execution_windows": {"OUT": execution(), "MAY": execution()},
    }
    kwargs.update(options)
    return r.generate_roll_schedule(source, (target,), strategy(), **kwargs)


@pytest.mark.parametrize(
    "kind",
    [
        "linear",
        "front_loaded",
        "back_loaded",
        "exponential",
        "cosine",
        "logistic",
        "power",
        "smoothstep",
        "smootherstep",
        "immediate",
    ],
)
@pytest.mark.parametrize("count", [1, 3, 5, 20])
def test_profiles_have_n_plus_one_states_and_conserve_transfer(kind, count):
    spec = r.WeightProfileSpec(profile_type=kind, transfer_steps=count)
    weights = r.generate_roll_weights(spec)
    assert len(weights) == count + 1 and weights[0] == 0 and weights[-1] == 1
    assert all(0 <= a <= b <= 1 for a, b in itertools.pairwise(weights))
    deltas = r.calculate_incremental_weights(weights)
    with localcontext() as ctx:
        ctx.prec = 80
        assert abs(sum(deltas, D(0)) - 1) <= D("1e-32")


def test_linear_weights_distinguish_targets_from_incremental_transfers():
    weights = r.generate_linear_weights(5)
    assert weights == (D(0), D(".2"), D(".4"), D(".6"), D(".8"), D(1))
    assert r.calculate_incremental_weights(weights) == (D(".2"),) * 5
    assert r.calculate_cumulative_weights((D(".2"),) * 5) == weights


def test_decimal_context_is_isolated_and_generators_are_supported():
    with localcontext() as ctx:
        ctx.prec = 6
        weights = r.generate_linear_weights(3)
        assert ctx.prec == 6
        assert len(str(weights[1])) > 25
        assert r.validate_weights(
            (r.ContractWeight(str(i), w) for i, w in enumerate((D(".2"), D(".8"))))
        )


@pytest.mark.parametrize("bad", [True, 0, -1, D("1.5")])
def test_invalid_transfer_counts_are_rejected(bad):
    with pytest.raises((ValueError, TypeError)):
        r.WeightProfileSpec(transfer_steps=bad)


def test_custom_profiles_and_step_caps():
    assert r.generate_custom_weights([0, D(".25"), 1]) == (D(0), D(".25"), D(1))
    with pytest.raises(r.InvalidRollSpecification):
        r.generate_custom_weights([0, D(".6"), D(".5"), 1])
    with pytest.raises(r.InvalidRollSpecification):
        r.generate_linear_weights(2, maximum_step_transfer=D(".4"))
    assert r.resample_weight_profile((0, 1), 4) == (
        D(0),
        D(".25"),
        D(".5"),
        D(".75"),
        D(1),
    )
    assert r.redistribute_weights(D(".4"), 2) == (D(".4"), D(".7"), D(1))


def test_transfer_matrix_handles_multiple_sources_and_targets():
    previous = (r.ContractWeight("A", D(".7")), r.ContractWeight("B", D(".3")))
    target = (r.ContractWeight("C", D(".4")), r.ContractWeight("D", D(".6")))
    transfers = r.calculate_transfer_matrix(previous, target)
    assert tuple(
        (t.source_contract_id, t.target_contract_id, t.weight) for t in transfers
    ) == (("A", "C", D(".4")), ("A", "D", D(".3")), ("B", "D", D(".3")))
    assert r.validate_transfer_matrix(previous, target, transfers)
    assert r.validate_exposure_conservation(previous, target)
    with pytest.raises(r.InvalidRollSpecification):
        r.calculate_transfer_matrix(previous, (r.ContractWeight("C", D(".9")),))


def observation(
    identifier,
    contract_id,
    value,
    *,
    day=4,
    published=None,
    recorded=None,
    revision=None,
    preliminary=False,
    source="test",
    kind="volume",
):
    return r.RollMarketObservation(
        identifier,
        contract_id,
        kind,
        D(value),
        stamp(day, 0),
        stamp(day, 16),
        published or stamp(day, 17),
        stamp(day, 18),
        recorded or stamp(day, 19),
        revision_id=revision,
        is_preliminary=preliminary,
        source_id=source,
    )


def test_revision_availability_prevents_lookahead_and_uses_recording_time():
    preliminary = observation("pre", "OUT", "100", preliminary=True)
    official = replace(
        preliminary,
        observation_id="official",
        value=D(90),
        is_preliminary=False,
        published_at=stamp(5, 9),
        received_at=stamp(5, 10),
        recorded_at=stamp(5, 11),
        revision_id="2",
    )
    settings = r.ObservationSettings(allow_preliminary=True)
    provider = r.InMemoryObservationProvider((official, preliminary), settings=settings)
    assert provider.get_latest_observation("OUT", "volume", stamp(4, 20)) == preliminary
    assert provider.get_latest_observation("OUT", "volume", stamp(5, 10)) == preliminary
    assert provider.get_latest_observation("OUT", "volume", stamp(5, 12)) == official
    assert (
        r.InMemoryObservationProvider((preliminary,)).get_latest_observation(
            "OUT", "volume", stamp(4, 20)
        )
        is None
    )


def test_crossover_requires_synchronised_consecutive_available_observations():
    records = tuple(
        observation(f"{day}-{name}", name, value, day=day)
        for day in (4, 5)
        for name, value in (("OUT", "100"), ("IN", "130"))
    )
    provider = r.InMemoryObservationProvider(records)
    result = r.detect_persistent_volume_crossover(
        "OUT", "IN", provider, as_of=stamp(5, 20), threshold=D("1.2")
    )
    assert result.triggered is True and len(result.observation_ids) == 4
    missing = r.InMemoryObservationProvider(
        tuple(o for o in records if o.observation_id != "5-IN")
    )
    with pytest.raises(r.UnavailableObservation):
        r.detect_volume_crossover("OUT", "IN", missing, as_of=stamp(5, 20))
    with pytest.raises(r.UnavailableObservation):
        r.calculate_volume_ratio(0, 100)
    assert r.calculate_volume_share(100, 300) == D(".75")


def test_missing_whole_observation_period_breaks_required_window():
    records = tuple(
        observation(f"{day}-{name}", name, "100", day=day)
        for day in (4, 6)
        for name in ("OUT", "IN")
    )
    settings = r.ObservationSettings(
        expected_period_ends=(stamp(4, 16), stamp(5, 16), stamp(6, 16))
    )
    provider = r.InMemoryObservationProvider(records, settings=settings)
    with pytest.raises(r.UnavailableObservation):
        r.detect_persistent_volume_crossover(
            "OUT", "IN", provider, as_of=stamp(6, 20), settings=settings
        )


def test_source_conflicts_staleness_and_duplicate_ids_are_explicit():
    one = observation("one", "OUT", "100")
    two = replace(one, observation_id="two", source_id="other", value=D(200))
    provider = r.InMemoryObservationProvider((one, two))
    with pytest.raises(r.ConflictingObservation):
        provider.get_latest_observation("OUT", "volume", stamp(4, 20))
    preferred = r.InMemoryObservationProvider(
        (one, two), settings=r.ObservationSettings(source_priority=("other",))
    )
    assert preferred.get_latest_observation("OUT", "volume", stamp(4, 20)).value == 200
    assert preferred.get_latest_observation("OUT", "volume", stamp(10, 20)) is None
    with pytest.raises(r.ConflictingObservation):
        r.InMemoryObservationProvider((one, replace(one, value=D(1))))


@pytest.mark.parametrize("value", [D("-1"), D("NaN"), D("Infinity"), True, 1.5])
def test_invalid_volume_is_rejected(value):
    with pytest.raises((ValueError, TypeError)):
        replace(observation("one", "OUT", "1"), value=value)


def test_observation_view_rejects_future_requests():
    view = r.ObservationView(r.InMemoryObservationProvider(()), stamp())
    with pytest.raises(r.RollInformationLeakError):
        view.get_latest_observation("OUT", "volume", stamp(5))


def test_irregular_agricultural_chain_selects_may_without_inventing_april():
    source = contract()
    may = contract("MAY", 5, deadline=stamp(15, 16, month=4))
    july = contract("JULY", 7, deadline=stamp(15, 16, month=6))

    def eligible(c):
        return r.validate_roll_eligibility(
            c, as_of=stamp(), outgoing=source, trading_available=True
        )

    for universe in ((may, july), (july, may)):
        assert (
            r.select_roll_contract(
                source,
                universe,
                r.ContractSelectionSpec(),
                as_of=stamp(),
                eligibility=eligible,
            ).contract_id
            == "MAY"
        )
    second = r.select_roll_contract(
        source,
        (july, may),
        r.ContractSelectionSpec("nth_deferred", deferred_rank=2),
        as_of=stamp(),
        eligibility=eligible,
    )
    assert second.contract_id == "JULY"


def test_unknown_listing_or_calendar_is_not_confirmed_eligibility():
    c = replace(contract(), listing_known_at=None)
    result = r.validate_roll_eligibility(c, as_of=stamp())
    assert not result.eligible and {"confirmed_listing", "trading_availability"} <= set(
        result.unresolved_constraints
    )
    with pytest.raises(r.RollInformationLeakError):
        r.validate_roll_eligibility(
            replace(c, lifecycle=replace(c.lifecycle, as_of=stamp(5))), as_of=stamp()
        )


def test_common_windows_preserve_gaps_and_never_extend_deadlines():
    source, target = contract(), contract("IN", 5)
    left = IntervalSet(
        (
            TimeInterval(stamp(4, 9), stamp(4, 12)),
            TimeInterval(stamp(4, 13), stamp(4, 16)),
        )
    )
    right = IntervalSet((TimeInterval(stamp(4, 10), stamp(4, 15)),))
    spec = r.RollWindowSpec(transfer_steps=1, policy="fixed_start")
    windows = r.generate_roll_window(
        spec,
        (source, target),
        as_of=stamp(),
        hard_deadline=stamp(4, 14),
        timezone="UTC",
        execution_windows={"OUT": left, "IN": right},
    )
    assert windows[0].intervals == IntervalSet(
        (
            TimeInterval(stamp(4, 10), stamp(4, 12)),
            TimeInterval(stamp(4, 13), stamp(4, 14)),
        )
    )
    assert r.validate_roll_window(windows, as_of=stamp(), hard_deadline=stamp(4, 14))


def test_intraday_partition_uses_exact_microseconds_and_keeps_breaks():
    source = contract()
    intervals = execution((4,))
    windows = r.generate_roll_window(
        r.RollWindowSpec(
            window_type="intraday", transfer_steps=3, policy="fixed_start"
        ),
        (source,),
        as_of=stamp(),
        timezone="UTC",
        execution_windows={"OUT": intervals},
    )
    assert len(windows) == 3
    assert sum(
        (i.end - i.start for w in windows for i in w.intervals.intervals), timedelta()
    ) == timedelta(hours=7)


def test_date_only_deadline_requires_explicit_cutoff():
    source = contract()
    event = replace(
        source.lifecycle.events[0], event_type="LTD", value=date(2027, 1, 15)
    )
    source = replace(source, lifecycle=replace(source.lifecycle, events=(event,)))
    with pytest.raises(r.UnknownRollEligibility):
        r.get_roll_deadline(source, as_of=stamp())
    result = r.get_roll_deadline(
        source,
        as_of=stamp(),
        date_cutoff_resolver=lambda c, s, day, as_of: stamp(day.day, 16),
    )
    assert result.timestamp == stamp(15, 16)


def test_generated_schedule_has_five_transfers_and_never_claims_execution():
    schedule = plan()
    assert len(schedule.steps) == 5 and schedule.steps[2].target_weights[0].weight == D(
        ".6"
    )
    assert sum(t.weight for t in schedule.steps[2].incremental_transfers) == D(".2")
    assert r.validate_roll_schedule(schedule)
    assert r.get_roll_progress(schedule, as_of=stamp(20)) == 0
    assert r.get_roll_state(schedule, as_of=stamp(20)) == r.RollScheduleStatus.TRIGGERED
    fills = (
        r.RollFill(
            schedule.steps[0].step_id, D(".5"), stamp(4, 10), stamp(4, 11), "fill-1"
        ),
    )
    assert r.get_roll_progress(schedule, fills=fills, as_of=stamp(4, 12)) == D(".1")
    assert (
        r.get_roll_state(schedule, fills=fills, as_of=stamp(4, 12))
        == r.RollScheduleStatus.IN_PROGRESS
    )


def test_only_external_complete_fills_establish_completion():
    schedule = plan()
    fills = tuple(
        r.RollFill(
            step.step_id,
            D(1),
            step.eligible_execution_window.intervals[0].start + timedelta(hours=1),
            stamp(8, 17),
            f"fill-{i}",
        )
        for i, step in enumerate(schedule.steps)
    )
    assert (
        r.get_roll_state(schedule, fills=fills, as_of=stamp(8, 18))
        == r.RollScheduleStatus.COMPLETED
    )
    assert (
        r.get_roll_state(schedule, fills=fills, as_of=stamp(8, 16))
        != r.RollScheduleStatus.COMPLETED
    )
    with pytest.raises(r.InvalidRollSpecification):
        r.get_roll_progress(schedule, fills=fills + fills[:1], as_of=stamp(8, 18))


def test_hard_transfer_constraint_cannot_be_relaxed_by_compression():
    source, target = contract(), contract("MAY", 5)
    spec = strategy(
        constraints=(
            r.RollConstraint("limit", kind="maximum_transfer", threshold=D(".1")),
        ),
        infeasible_policy="compress_window",
    )
    with pytest.raises(r.InfeasibleRollError):
        r.generate_roll_schedule(
            source,
            (target,),
            spec,
            as_of=stamp(),
            trigger_at=stamp(),
            timezone="UTC",
            require_verified=False,
            execution_windows={"OUT": execution(), "MAY": execution()},
        )


def test_infeasible_window_reports_failure_and_compression_revalidates_weights():
    source, target = contract(), contract("MAY", 5)
    kwargs = {
        "as_of": stamp(),
        "trigger_at": stamp(),
        "timezone": "UTC",
        "require_verified": False,
        "execution_windows": {"OUT": execution((4, 5)), "MAY": execution((4, 5))},
    }
    failed = r.generate_roll_schedule(
        source, (target,), strategy(infeasible_policy="return_infeasible"), **kwargs
    )
    assert failed.status == r.RollScheduleStatus.INFEASIBLE and not failed.steps
    compressed = r.generate_roll_schedule(
        source, (target,), strategy(infeasible_policy="compress_window"), **kwargs
    )
    assert len(compressed.steps) == 2 and compressed.steps[0].target_weights[
        0
    ].weight == D(".5")
    assert compressed.warnings and r.validate_roll_schedule(compressed)


def test_exposure_mapping_preserves_barrels_and_exposes_rounding_residual():
    weights = (r.ContractWeight("OUT", D(".6")), r.ContractWeight("IN", D(".4")))
    specs = (
        r.ContractExposureSpec("OUT", 1000, "volume", "barrel", known_at=stamp()),
        r.ContractExposureSpec("IN", 100, "volume", "barrel", known_at=stamp()),
    )
    result = r.map_roll_exposure(weights, 10000, specs, as_of=stamp())
    assert tuple(v.rounded_quantity for v in result) == (D(6), D(40))
    assert sum(v.actual_exposure for v in result) == 10000
    rounded = r.map_roll_exposure(
        weights, 10100, specs, as_of=stamp(), rounding_policy="floor"
    )
    assert sum(v.residual_exposure for v in rounded) == 100
    with pytest.raises(r.InvalidRollSpecification):
        r.map_roll_exposure(weights, 10100, specs, as_of=stamp())


def test_energy_and_capacity_are_explicitly_different_bases():
    weight = (r.ContractWeight("FEB", D(1)),)
    feb = r.ContractExposureSpec(
        "FEB", 672, "energy", "MWh", lot_size=D(".000001"), known_at=stamp()
    )
    mapped = r.map_roll_exposure(
        weight, 744, (feb,), as_of=stamp(), rounding_policy="nearest"
    )[0]
    assert mapped.rounded_quantity == D("1.107143")
    assert mapped.residual_exposure != 0
    with pytest.raises(r.InvalidRollSpecification):
        r.map_roll_exposure(
            (r.ContractWeight("A", D(".5")), r.ContractWeight("B", D(".5"))),
            1,
            (
                r.ContractExposureSpec("A", 1, "energy", "MWh", known_at=stamp()),
                r.ContractExposureSpec(
                    "B", 1, "power_capacity", "MW", known_at=stamp()
                ),
            ),
            as_of=stamp(),
        )


def test_constant_maturity_interpolation_and_nonbracketed_rejection():
    assert calculate_constant_maturity_weights(20, 60, 30) == (D(".75"), D(".25"))
    assert r.calculate_weighted_average_maturity((D(".75"), D(".25")), (20, 60)) == 30
    with pytest.raises(r.InfeasibleRollError):
        calculate_constant_maturity_weights(20, 60, 70)
    with pytest.raises(r.InfeasibleRollError):
        calculate_constant_maturity_weights(20, 20, 20)


def test_registry_is_atomic_frozen_and_point_in_time():
    registry = r.RollStrategyRegistry()
    original = strategy()
    registry.register_many(strategies=(original,))
    amended = replace(
        original, version="2", published_at=stamp(5), recorded_at=stamp(6)
    )
    registry.register_many(strategies=(amended,))
    assert (
        r.get_roll_strategy(
            original.strategy_id,
            as_of=stamp(),
            on_date=date(2027, 1, 4),
            registry=registry,
        ).version
        == "1"
    )
    assert (
        r.get_roll_strategy(
            original.strategy_id,
            as_of=stamp(7),
            on_date=date(2027, 1, 7),
            registry=registry,
        ).version
        == "2"
    )
    snapshot = registry.snapshot()
    with pytest.raises(r.InvalidRollSpecification):
        registry.register_many(strategies=(amended,))
    assert registry.snapshot() is snapshot
    registry.freeze()
    with pytest.raises(r.InvalidRollSpecification):
        registry.register_many(strategies=(replace(original, version="3"),))
    assert not registry.clone().is_frozen()


def test_schedule_amendments_preserve_original_and_past_instructions():
    original = plan()
    paused = r.pause_roll(original, as_of=stamp(4, 9), reason="synthetic closure")
    assert paused.revision == 2 and paused.supersedes == original.content_hash
    assert (
        original.status == r.RollScheduleStatus.TRIGGERED
        and paused.status == r.RollScheduleStatus.PAUSED
    )
    changed = replace(original.steps[0], status="cancelled")
    with pytest.raises(r.InvalidRollSpecification):
        r.revise_roll_schedule(
            original,
            as_of=stamp(5),
            steps=(changed, *original.steps[1:]),
            reason="invalid rewrite",
        )


def test_safe_persistence_roundtrip_and_configuration_rejection():
    from commodex.core.calendar.serialisation import dumps, loads

    schedule = plan()
    assert loads(dumps(schedule)) == schedule
    assert loads(dumps(strategy())) == strategy()
    with pytest.raises(r.InvalidRollSpecification):
        r.roll_strategy_from_json('{"strategy_id":"x","unknown":1}')
    with pytest.raises(r.InvalidRollSpecification):
        r.roll_strategy_from_json('{"strategy_id":"x","strategy_id":"y"}')
    with pytest.raises(r.InvalidRollSpecification):
        r.roll_strategy_from_json('{"strategy_id":"x","trigger":{"threshold":NaN}}')


def test_raw_liquidity_dimensions_cannot_be_mixed_and_hysteresis_is_explicit():
    scores = r.calculate_liquidity_scores(
        {"volume": {"A": 10, "B": 20}, "spread": {"A": 1, "B": 2}},
        {"volume": 1, "spread": -1},
    )
    assert scores == (("A", D(0)), ("B", D(0)))
    with pytest.raises(r.InvalidRollSpecification):
        r.calculate_liquidity_scores(
            {"volume": {"A": 1}}, {"volume": 1}, normalisation="raw"
        )
    assert (
        r.apply_liquidity_hysteresis(
            "A", (("A", 1), ("B", D("1.05"))), switch_margin=D(".1")
        )
        == "A"
    )


def test_future_execution_schedule_is_rejected_even_in_research_mode():
    source, target = contract(), contract("IN", 5)
    future = r.RollExecutionSchedule(
        "OUT", execution(), stamp(5), stamp(5), "1", "hash", "tz-version"
    )
    with pytest.raises(r.RollInformationLeakError):
        r.generate_roll_window(
            r.RollWindowSpec(transfer_steps=1, policy="fixed_start"),
            (source, target),
            as_of=stamp(),
            timezone="UTC",
            execution_windows={"OUT": future, "IN": execution()},
        )


def test_largest_remainder_keeps_residual_visible_and_requires_equal_lot_exposure():
    weights = (r.ContractWeight("A", D(".5")), r.ContractWeight("B", D(".5")))
    specs = tuple(
        r.ContractExposureSpec(key, 1, known_at=stamp()) for key in ("A", "B")
    )
    allocation = r.map_roll_exposure(
        weights, 3, specs, as_of=stamp(), rounding_policy="largest_remainder"
    )
    assert tuple(a.rounded_quantity for a in allocation) == (D(2), D(1))
    assert sum(a.residual_exposure for a in allocation) == 0
    with pytest.raises(r.InvalidRollSpecification):
        r.map_roll_exposure(
            weights,
            3,
            (specs[0], replace(specs[1], exposure_per_contract=2)),
            as_of=stamp(),
            rounding_policy="largest_remainder",
        )


def test_alternative_target_is_selected_without_extending_the_deadline():
    source = contract()
    first = contract("MAY", 5)
    second = contract("JULY", 7)
    schedule = r.generate_roll_schedule(
        source,
        (first, second),
        strategy(infeasible_policy="select_alternative"),
        as_of=stamp(),
        trigger_at=stamp(),
        timezone="UTC",
        require_verified=False,
        execution_windows={
            "OUT": execution(),
            "MAY": IntervalSet(()),
            "JULY": execution(),
        },
    )
    assert schedule.incoming_contracts == ("JULY",) and schedule.hard_deadline == stamp(
        15, 16
    )
    assert any(step[0] == "alternative_target" for step in schedule.trace)


def test_multi_source_roll_conserves_initial_allocation():
    sources = (contract("A", 3), contract("B", 4))
    target = contract("JULY", 7)
    initial = (r.ContractWeight("A", D(".7")), r.ContractWeight("B", D(".3")))
    schedule = r.generate_multi_contract_roll(
        sources,
        (target,),
        strategy(),
        as_of=stamp(),
        trigger_at=stamp(),
        timezone="UTC",
        require_verified=False,
        initial_weights=initial,
        execution_windows={key: execution() for key in ("A", "B", "JULY")},
    )
    assert schedule.outgoing_contracts == ("A", "B")
    assert schedule.initial_weights == initial and schedule.terminal_weights == (
        r.ContractWeight("JULY", D(1)),
    )
    assert r.validate_roll_schedule(schedule)


def test_synchronous_multi_leg_plans_intersect_actual_execution_intervals():
    one_source, one_target = contract("OUT", 3), contract("MAY", 5)
    two_source, two_target = contract("OTHER", 3), contract("JULY", 7)
    windows = IntervalSet(
        TimeInterval(stamp(day, 10), stamp(day, 15)) for day in (4, 5, 6, 7, 8)
    )
    common = {
        "strategy": strategy(),
        "trigger_at": stamp(),
        "timezone": "UTC",
        "require_verified": False,
    }
    legs = {
        "one": dict(
            common,
            outgoing_contract=one_source,
            contract_universe=(one_target,),
            execution_windows={"OUT": execution(), "MAY": execution()},
        ),
        "two": dict(
            common,
            outgoing_contract=two_source,
            contract_universe=(two_target,),
            execution_windows={"OTHER": windows, "JULY": windows},
        ),
    }
    combined = r.generate_multi_leg_roll(legs, as_of=stamp(), policy="synchronised")
    assert len(combined.schedules) == 2
    assert combined.schedules[0].steps[0].eligible_execution_window == IntervalSet(
        (TimeInterval(stamp(4, 10), stamp(4, 15)),)
    )
    assert all(r.validate_roll_schedule(schedule) for schedule in combined.schedules)


def test_csv_provider_parses_only_data_and_preserves_availability(tmp_path):
    import csv
    from dataclasses import fields

    record = observation("csv-1", "OUT", "123")
    path = tmp_path / "observations.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=[f.name for f in fields(record)])
        writer.writeheader()
        values = {f.name: getattr(record, f.name) for f in fields(record)}
        for key in (
            "observation_timestamp",
            "observation_period_end",
            "published_at",
            "received_at",
            "recorded_at",
        ):
            values[key] = values[key].isoformat()
        for key in ("is_preliminary", "is_corrected"):
            values[key] = str(values[key]).lower()
        writer.writerow(values)
    provider = r.CSVObservationProvider.from_csv(path)
    assert provider.get_latest_observation("OUT", "volume", stamp(4, 20)) == record
    assert provider.get_latest_observation("OUT", "volume", stamp(4, 18)) is None


def test_roll_schedule_history_never_replaces_an_earlier_decision():
    original = plan()
    revised = r.pause_roll(original, as_of=stamp(5), reason="known amendment")
    registry = r.RollStrategyRegistry()
    registry.register_many(schedules=(original, revised))
    assert (
        r.get_roll_schedule_as_of(original.schedule_id, stamp(), registry=registry)
        == original
    )
    assert (
        r.get_roll_schedule_as_of(original.schedule_id, stamp(5), registry=registry)
        == revised
    )
    with pytest.raises(r.RollInformationLeakError):
        r.get_roll_progress(revised, as_of=stamp())


def test_immediate_profile_transfers_at_the_declared_step():
    assert r.generate_roll_weights(
        r.WeightProfileSpec(
            profile_type="immediate", transfer_steps=5, immediate_step=3
        )
    ) == tuple(map(D, (0, 0, 0, 1, 1, 1)))
    with pytest.raises(r.InvalidRollSpecification):
        r.WeightProfileSpec(transfer_steps=5, immediate_step=6)


def test_use_last_available_policy_is_explicit_and_age_bounded():
    records = (
        observation("4-out", "OUT", "100"),
        observation("4-in", "IN", "130"),
        observation("5-out", "OUT", "110", day=5),
    )
    provider = r.InMemoryObservationProvider(records)
    with pytest.raises(r.UnavailableObservation):
        r.detect_volume_crossover("OUT", "IN", provider, as_of=stamp(5, 20))
    result = r.detect_volume_crossover(
        "OUT",
        "IN",
        provider,
        as_of=stamp(5, 20),
        observation_policy="use_last_available",
    )
    assert result.triggered and result.observation_ids == ("4-out", "4-in")
    assert result.trace[-1][1] == "use_last_available"
    with pytest.raises(r.UnavailableObservation):
        r.detect_volume_crossover(
            "OUT",
            "IN",
            provider,
            as_of=stamp(10, 20),
            observation_policy="use_last_available",
        )


def test_complete_observation_window_requires_an_explicit_eligible_period_inventory():
    provider = r.InMemoryObservationProvider(
        (observation("out", "OUT", "1"), observation("in", "IN", "2"))
    )
    with pytest.raises(r.InvalidRollSpecification):
        r.detect_volume_crossover(
            "OUT",
            "IN",
            provider,
            as_of=stamp(4, 20),
            observation_policy="require_complete_window",
        )
    settings = r.ObservationSettings(expected_period_ends=(stamp(4, 16),))
    assert r.detect_volume_crossover(
        "OUT",
        "IN",
        provider,
        as_of=stamp(4, 20),
        observation_policy="require_complete_window",
        settings=settings,
    ).triggered


@pytest.mark.parametrize(
    "factor", ["volume", "open_interest", "volatility", "estimated_roll_cost"]
)
def test_absolute_thresholds_use_only_external_visible_observations(factor):
    provider = r.InMemoryObservationProvider(
        (observation("value", "OUT", "10", kind=factor),)
    )
    trigger = r.RollTriggerSpec(
        "observation_threshold", observation_type=factor, threshold=D(5), comparison=">"
    )
    result = r.evaluate_roll_trigger(
        trigger,
        contract(),
        contract("IN", 5),
        as_of=stamp(4, 20),
        observation_provider=provider,
    )
    assert result.triggered and result.observation_ids == ("value",)


def test_conditional_trigger_evaluates_only_its_selected_branch():
    from commodex.core.calendar.date_rules import RuleContext

    provider = r.InMemoryObservationProvider((observation("value", "OUT", "10"),))
    condition = r.RollTriggerSpec("fixed_date", fixed_date=date(2027, 1, 4))
    yes = r.RollTriggerSpec(
        "observation_threshold", observation_type="volume", threshold=5
    )
    no = r.RollTriggerSpec("custom", custom_id="unregistered@1")
    result = r.evaluate_roll_trigger(
        r.RollTriggerSpec("conditional", children=(condition, yes, no)),
        contract(),
        contract("IN", 5),
        as_of=stamp(4, 20),
        observation_provider=provider,
        date_context=RuleContext(timezone="UTC"),
    )
    assert result.triggered and ("conditional_branch", 1) in result.trace


def test_holding_period_uses_an_information_dated_position_entry():
    from commodex.core.calendar.lifecycle.types import ExternalEventRecord

    entry = ExternalEventRecord("entry", stamp(4, 9), stamp(4, 9), stamp(4, 10))
    trigger = r.RollTriggerSpec(
        "fixed_holding_period", holding_period=timedelta(hours=2)
    )
    assert not r.evaluate_roll_trigger(
        trigger, contract(), contract("IN", 5), as_of=stamp(4, 10), holding_start=entry
    ).triggered
    assert r.evaluate_roll_trigger(
        trigger, contract(), contract("IN", 5), as_of=stamp(4, 12), holding_start=entry
    ).triggered
    with pytest.raises(r.RollInformationLeakError):
        r.evaluate_roll_trigger(
            trigger,
            contract(),
            contract("IN", 5),
            as_of=stamp(4, 9),
            holding_start=entry,
        )


def prefix_fills(schedule, count=2):
    return tuple(
        r.RollFill(
            step.step_id,
            D(1),
            step.eligible_execution_window.intervals[0].start + timedelta(hours=1),
            step.eligible_execution_window.intervals[0].start + timedelta(hours=1),
            f"prefix-{index}",
        )
        for index, step in enumerate(schedule.steps[:count])
    )


def interruption_notice(schedule, *, published=None):
    return r.RollOverride(
        "synthetic-closure",
        schedule.content_hash,
        "Synthetic emergency closure",
        published or stamp(6, 7),
        stamp(6, 8),
        stamp(6, 8),
    )


def remaining_windows():
    return tuple(
        r.RollWindow(
            date(2027, 1, day),
            IntervalSet((TimeInterval(stamp(day, 9), stamp(day, 16)),)),
        )
        for day in (7, 8)
    )


def test_interrupted_roll_preserves_confirmed_prefix_and_redistributes_residual():
    original = plan()
    fills = prefix_fills(original)
    revised = r.revise_interrupted_roll(
        original,
        remaining_windows(),
        as_of=stamp(6),
        override=interruption_notice(original),
        fills=fills,
    )
    assert original.steps[2].target_weights[0].weight == D(".6")
    assert revised.steps[:2] == original.steps[:2]
    assert revised.steps[2].target_weights[0].weight == D(".7")
    assert revised.steps[3].target_weights[0].weight == 1
    assert tuple(t.weight for t in revised.steps[2].incremental_transfers) == (D(".3"),)
    assert revised.supersedes == original.content_hash and revised.revision == 2
    assert r.get_roll_progress(revised, fills=fills, as_of=stamp(6)) == D(".4")
    assert r.validate_roll_schedule(revised)


def test_interruption_requires_explicit_confirmation_and_obeys_original_hard_limits():
    original = plan()
    with pytest.raises(r.InvalidRollSpecification):
        r.revise_interrupted_roll(
            original,
            remaining_windows(),
            as_of=stamp(6),
            override=interruption_notice(original),
        )
    source, target = contract(), contract("MAY", 5)
    constrained = r.generate_roll_schedule(
        source,
        (target,),
        strategy(
            constraints=(
                r.RollConstraint(
                    "step-cap", kind="maximum_transfer", threshold=D(".25")
                ),
            )
        ),
        as_of=stamp(),
        trigger_at=stamp(),
        timezone="UTC",
        require_verified=False,
        execution_windows={"OUT": execution(), "MAY": execution()},
    )
    with pytest.raises(r.InfeasibleRollError):
        r.revise_interrupted_roll(
            constrained,
            remaining_windows(),
            as_of=stamp(6),
            override=interruption_notice(constrained),
            fills=prefix_fills(constrained),
            constraints=(),
        )


def test_interruption_rejects_unavailable_notices_and_deadline_extensions():
    original = plan()
    fills = prefix_fills(original)
    with pytest.raises(r.RollInformationLeakError):
        r.revise_interrupted_roll(
            original,
            remaining_windows(),
            as_of=stamp(6),
            override=interruption_notice(original, published=stamp(7)),
            fills=fills,
        )
    late = (
        r.RollWindow(
            date(2027, 1, 18), IntervalSet((TimeInterval(stamp(18, 9), stamp(18, 16)),))
        ),
    )
    with pytest.raises(r.InfeasibleRollError):
        r.revise_interrupted_roll(
            original,
            late,
            as_of=stamp(6),
            override=interruption_notice(original),
            fills=fills,
            policy="extend",
        )


def test_tiny_unfilled_fraction_cannot_round_into_actual_completion():
    schedule = plan()
    fills = tuple(
        r.RollFill(
            step.step_id,
            D(1),
            step.eligible_execution_window.intervals[0].start + timedelta(hours=1),
            stamp(8, 17),
            f"full-{index}",
        )
        for index, step in enumerate(schedule.steps[:-1])
    )
    last = schedule.steps[-1]
    near = r.RollFill(
        last.step_id, D("0." + "9" * 100), stamp(8, 10), stamp(8, 17), "almost"
    )
    with localcontext() as ctx:
        ctx.prec = 6
        assert (
            r.get_roll_state(schedule, fills=(*fills, near), as_of=stamp(8, 18))
            == r.RollScheduleStatus.IN_PROGRESS
        )
        assert (
            r.get_roll_progress(schedule, fills=(*fills, near), as_of=stamp(8, 18)) < 1
        )
    assert (
        r.get_remaining_roll_exposure(
            schedule, fills=(*fills, near), as_of=stamp(8, 18)
        )[-1][1][0][2]
        > 0
    )


def methodology(version="1", *, published=None, recorded=None):
    windows = tuple(
        r.RollWindow(
            date(2027, 1, day),
            IntervalSet((TimeInterval(stamp(day, 9), stamp(day, 16)),)),
        )
        for day in (4, 5, 6, 7, 8)
    )
    return r.IndexRollMethodology(
        "SYNTHETIC.INDEX",
        "SYNTHETIC.PROVIDER",
        version,
        date(2027, 1, 1),
        None,
        published or stamp(1, 0, month=12, year=2026),
        recorded or stamp(1, 0, month=12, year=2026),
        "SYNTHETIC.INDEX.CALENDAR",
        "1",
        "UTC",
        ("MAY",),
        windows,
    )


def test_index_methodology_selection_and_compilation_are_point_in_time():
    initial = methodology()
    amended = methodology("2", published=stamp(5), recorded=stamp(6))
    registry = r.IndexMethodologyRegistry((initial, amended))
    assert (
        registry.get(
            initial.methodology_id,
            as_of=stamp(),
            on_date=date(2027, 1, 4),
            require_verified=False,
        )
        == initial
    )
    assert (
        registry.get(
            initial.methodology_id,
            as_of=stamp(6),
            on_date=date(2027, 1, 6),
            require_verified=False,
        )
        == amended
    )
    with pytest.raises(r.InvalidRollSpecification):
        registry.get(initial.methodology_id, as_of=stamp(), on_date=date(2027, 1, 4))
    compiled = r.build_index_roll_strategy(
        initial,
        strategy(),
        as_of=stamp(),
        on_date=date(2027, 1, 4),
        require_verified=False,
    )
    assert (
        compiled.methodology == initial
        and compiled.selector.designated_contract_ids == ("MAY",)
    )
    assert compiled.window.explicit_windows == initial.transfer_windows
    schedule = r.generate_roll_schedule(
        contract(),
        (contract("MAY", 5),),
        compiled,
        as_of=stamp(),
        trigger_at=stamp(),
        timezone="UTC",
        require_verified=False,
        execution_windows={"OUT": execution(), "MAY": execution()},
    )
    assert len(schedule.steps) == 5 and schedule.strategy_spec.methodology == initial
    assert not r.get_roll_coverage(schedule)["official_index_methodology_verified"]


def test_labelled_overnight_window_keeps_its_designated_trade_date():
    window = r.RollWindow(
        date(2027, 1, 5), IntervalSet((TimeInterval(stamp(4, 22), stamp(5, 2)),))
    )
    spec = r.RollWindowSpec("custom", transfer_steps=1, explicit_windows=(window,))
    result = r.generate_roll_window(
        spec,
        (contract(),),
        as_of=stamp(),
        timezone="UTC",
        execution_windows={"OUT": window.intervals},
    )
    assert result == (window,) and result[0].trade_date == date(2027, 1, 5)


def test_revised_plans_and_index_records_survive_safe_persistence():
    from commodex.core.calendar.serialisation import dumps, loads

    original = plan()
    revised = r.revise_interrupted_roll(
        original,
        remaining_windows(),
        as_of=stamp(6),
        override=interruption_notice(original),
        fills=prefix_fills(original),
    )
    assert loads(dumps(revised)) == revised
    assert loads(dumps(methodology())) == methodology()
    registry = r.RollStrategyRegistry()
    with pytest.raises(r.InvalidRollSpecification):
        registry.register_many(schedules=(revised,))
    registry.register_many(schedules=(original, revised))
    assert r.list_roll_revisions(
        original.schedule_id, registry=registry, as_of=stamp()
    ) == (original,)
    assert r.compare_roll_revisions(original, revised)["removed"]


def test_earliest_deadline_roll_can_start_before_its_hard_completion_cutoff():
    trigger = r.RollTriggerSpec("earliest_deadline", lead_time=timedelta(days=12))
    spec = replace(strategy(), trigger=trigger)
    schedule = r.generate_roll_schedule(
        contract(),
        (contract("MAY", 5),),
        spec,
        as_of=stamp(),
        timezone="UTC",
        require_verified=False,
        execution_windows={"OUT": execution(), "MAY": execution()},
    )
    assert (
        schedule.status == r.RollScheduleStatus.TRIGGERED
        and schedule.end_timestamp <= schedule.hard_deadline
    )


def test_physical_exposure_transitions_are_not_labelled_as_listed_futures_rolls():
    from commodex.core.calendar.lifecycle.enums import InstrumentType

    def physical(identifier, month):
        original = contract(identifier, month)
        reference = replace(
            original.reference, instrument_type=InstrumentType.PHYSICAL_AGREEMENT
        )
        return replace(
            original,
            reference=reference,
            lifecycle=replace(original.lifecycle, contract=reference),
            listed_at=None,
            listing_known_at=None,
        )

    source, target = physical("OTC_A", 3), physical("OTC_B", 5)
    spec = strategy(window=r.RollWindowSpec(end_date=date(2027, 1, 8)))
    schedule = r.generate_roll_schedule(
        source,
        (target,),
        spec,
        as_of=stamp(),
        trigger_at=stamp(),
        timezone="UTC",
        require_verified=False,
        execution_windows={"OTC_A": execution(), "OTC_B": execution()},
    )
    assert schedule.transition_kind == "contractual_exposure_transition"


def test_numeric_resource_bounds_reject_short_exponent_bombs():
    with pytest.raises(r.InvalidRollSpecification):
        r.ContractWeight("OUT", D("1e-100000000"))


def test_plan_cannot_be_marked_completed_without_fill_derived_state():
    with pytest.raises(r.InvalidRollSpecification):
        replace(plan(), status="completed")


def test_resume_requires_eligible_outstanding_execution_time():
    original = plan()
    paused = r.pause_roll(original, as_of=stamp(4, 9), reason="pause")
    with pytest.raises(r.InfeasibleRollError):
        r.resume_roll(paused, as_of=stamp(20), reason="too late")
    with pytest.raises(r.InfeasibleRollError):
        r.resume_roll(paused, as_of=stamp(5), reason="unfilled expired step")
    resumed = r.resume_roll(
        paused,
        as_of=stamp(5),
        reason="confirmed first step",
        fills=prefix_fills(original, 1),
    )
    assert resumed.status == r.RollScheduleStatus.PLANNED


def test_validation_cannot_drop_a_saved_strategy_hard_constraint():
    source, target = contract(), contract("MAY", 5)
    original = r.generate_roll_schedule(
        source,
        (target,),
        strategy(
            constraints=(
                r.RollConstraint("cap", kind="maximum_transfer", threshold=D(".25")),
            )
        ),
        as_of=stamp(),
        trigger_at=stamp(),
        timezone="UTC",
        require_verified=False,
        execution_windows={"OUT": execution(), "MAY": execution()},
    )
    changed = replace(original.steps[0], constraint_results=())
    with pytest.raises(r.InfeasibleRollError):
        r.validate_roll_schedule(
            replace(original, steps=(changed, *original.steps[1:]))
        )
