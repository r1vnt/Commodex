"""Synthetic period contracts test temporal measures, not official market compliance."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar import delivery_periods as delivery
from commodex.core.calendar import pricing_periods as p
from commodex.core.calendar.exceptions import CommodityCalendarError
from commodex.core.calendar.tenors import (
    CustomTenor,
    GasYear,
    Season,
    SeasonDefinition,
)
from commodex.core.calendar.types import (
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
    YearMonth,
    YearQuarter,
)

D = Decimal


def test_grid_cache_is_bounded_and_isolated_by_historical_period_fingerprint():
    p.clear_period_grid_cache()
    first = resolve(YearMonth(2027, 1))
    again = resolve(YearMonth(2027, 1), as_of=utc(day=6))
    grid = p.build_atomic_period_grid((first,))
    assert p.build_atomic_period_grid((first,)) is grid
    assert p.period_grid_cache_statistics().hits == 1
    assert p.build_atomic_period_grid((again,)) == grid
    assert p.period_grid_cache_statistics().misses == 2
    assert p.period_grid_cache_statistics().maxsize == 8


def test_grouped_batch_treats_different_component_counts_as_scalar_cells():
    quarter = resolve(YearQuarter(2027, 1))
    month = resolve(YearMonth(2027, 1))
    groups = [p.split_into_months(quarter), (month,)]
    values = p.calculate_period_weights_batch([quarter, month], groups)
    assert [len(v.component_weights) for v in values] == [3, 1]
    assert values == [
        p.calculate_period_weights(parent, parts)
        for parent, parts in zip((quarter, month), groups)
    ]


@pytest.mark.parametrize(
    "name", ["standard_calendar", "european_gas_synthetic", "synthetic_peakload"]
)
def test_packaged_profiles_are_synthetic_and_need_explicit_information_timestamps(name):
    selected = p.load_packaged_period_profile(name)
    assert selected.verification_status == "synthetic"
    assert selected.published_at is None and selected.recorded_at is None
    with pytest.raises(p.MissingHistoricalProfileError):
        resolve(YearMonth(2027, 1), selected)
    available = p.load_packaged_period_profile(
        name, published_at=utc(day=1), recorded_at=utc(day=1)
    )
    assert resolve(YearMonth(2027, 1), available).profile_version == available.version
    with pytest.raises(p.HistoricalPeriodCoverageError):
        resolve(YearMonth(2027, 1), available, strict=True)


def test_physical_and_market_volume_weight_inputs_cannot_be_interchanged():
    period = resolve(YearMonth(2027, 1))
    quantity = p.QuantityInterval(
        TimeInterval(period.start, period.end),
        D(100),
        "tonne",
        published_at=utc(day=1),
        recorded_at=utc(day=1),
    )
    with pytest.raises(p.IncompatibleWeightUnitError):
        p.calculate_period_weight(period, "market_volume", quantities=(quantity,))
    market = replace(quantity, quantity_kind="market_volume")
    assert (
        p.calculate_period_weight(
            period, "market_volume", quantities=(market,)
        ).raw_weight
        == 100
    )
    with pytest.raises(p.IncompatibleWeightUnitError):
        p.calculate_period_weight(period, "physical_mass", quantities=(market,))
    projected = replace(quantity, is_projected=True)
    with pytest.raises(p.HistoricalPeriodCoverageError):
        p.calculate_period_weight(period, "physical_mass", quantities=(projected,))
    assert p.calculate_period_weight(
        period,
        "physical_mass",
        quantities=(projected,),
        allow_projected_quantities=True,
    ).is_projected


def test_exact_intraday_window_roundtrips_through_native_tenor_parser():
    from commodex.core.calendar.tenors import IntradayTenor

    window = TimeInterval(utc(2027, 3, 28), utc(2027, 3, 28, 3, 15))
    parsed = p.parse_pricing_period(
        p.format_pricing_period(window), context=context(), profile=profile()
    )
    assert isinstance(parsed, IntradayTenor) and (parsed.start, parsed.end) == (
        window.start,
        window.end,
    )
    assert resolve(parsed).eligible_intervals == IntervalSet((window,))


def test_atomic_reconstruction_preserves_gaps_and_reports_residual_coverage():
    parent = resolve(YearMonth(2027, 1))
    first = TimeInterval(parent.start, utc(2027, 1, 10))
    second = TimeInterval(utc(2027, 1, 20), parent.end)
    atoms = (first, second)
    with pytest.raises(p.MissingComponentError):
        p.reconstruct_period_from_atoms(parent, atoms)
    partial = p.reconstruct_period_from_atoms(parent, atoms, require_complete=False)
    assert partial.eligible_intervals == IntervalSet(atoms)
    assert p.get_partially_covered_periods((parent,), atoms) == (parent,)
    assert p.get_uncovered_periods((parent,), atoms) == ()
    assert p.get_uncovered_atomic_intervals(
        (partial,), (TimeInterval(parent.start, parent.end),)
    ) == (TimeInterval(first.end, second.start),)


def test_overlap_matrix_uses_actual_elapsed_hours():
    march = resolve(YearMonth(2027, 3), profile(timezone="Europe/London"))
    matrix = p.get_period_overlap_matrix((march,), unit="hour")
    assert matrix.values == ((D(743),),)
    assert p.get_common_period_resolution((march,)) == timedelta(hours=743)


def test_next_weekend_skips_the_entire_current_weekend():
    selected = profile(weekend_days=(5, 6))
    for day in (16, 17):
        result = resolve("NWE", selected, reference_timestamp=utc(2027, 1, day))
        assert result.start == utc(2027, 1, 23) and result.end == utc(2027, 1, 25)


def test_tomorrow_next_requires_a_contractual_window():
    with pytest.raises(p.MissingPeriodContextError):
        resolve("TON")
    result = resolve(
        "TON", explicit_start=utc(2027, 1, 16, 8), explicit_end=utc(2027, 1, 17, 8)
    )
    assert result.start == utc(2027, 1, 16, 8) and result.end == utc(2027, 1, 17, 8)


def utc(year=2026, month=12, day=5, hour=0, minute=0):
    return UTCTimestamp(datetime(year, month, day, hour, minute, tzinfo=UTC))


def profile(**options):
    values = {
        "profile_id": "SYNTHETIC.CALENDAR",
        "timezone": "UTC",
        "monthly_resolution": "calendar",
        "balance_policy": "exclude_current",
        "published_at": utc(day=1),
        "recorded_at": utc(day=1),
        "verification_status": "synthetic",
        "default_weighting_method": "delivery_hours",
    }
    values.update(options)
    return p.PricingPeriodProfile(**values)


def context(selected=None, **options):
    values = {
        "reference_timestamp": utc(),
        "as_of": utc(),
        "period_profile": selected or profile(),
        "strict": False,
    }
    values.update(options)
    return p.PricingPeriodContext(**values)


def resolve(value, selected=None, **options):
    return p.resolve_pricing_period(value, context=context(selected, **options))


@pytest.mark.parametrize(
    ("month", "hours"),
    [
        (1, 744),
        (2, 672),
        (3, 743),
        (4, 720),
        (5, 744),
        (6, 720),
        (7, 744),
        (8, 744),
        (9, 720),
        (10, 745),
        (11, 720),
        (12, 744),
    ],
)
def test_london_delivery_hours_are_elapsed_not_days_times_24(month, hours):
    period = resolve(YearMonth(2027, month), profile(timezone="Europe/London"))
    assert delivery.get_period_delivery_hours(period) == hours
    assert delivery.get_period_delivery_day_count(period) == (
        28 if month == 2 else 30 if month in (4, 6, 9, 11) else 31
    )


def test_purpose_is_independent_of_identical_nominal_boundaries():
    pricing = resolve(YearMonth(2027, 3))
    physical = delivery.resolve_delivery_period(YearMonth(2027, 3), context=context())
    assert (pricing.start, pricing.end) == (physical.start, physical.end)
    assert (
        pricing.purpose == p.PeriodPurpose.PRICING
        and physical.purpose == p.PeriodPurpose.DELIVERY
    )
    with pytest.raises(p.IncompatiblePeriodError):
        p.intersect_periods(pricing, physical)


@pytest.mark.parametrize("text", ["JAN27", "F27", "2027-01"])
def test_existing_tenor_parser_is_reused(text):
    period = resolve(text)
    assert period.tenor == YearMonth(2027, 1)
    parsed = p.parse_pricing_period(
        p.format_pricing_period(period), context=context(), profile=profile()
    )
    assert parsed == period.tenor


def test_relative_month_policy_is_explicit_and_calendar_displacement_is_not_fixed_days():
    reference = utc(2027, 1, 15)
    assert resolve("M1", reference_timestamp=reference).tenor == YearMonth(2027, 2)
    assert resolve("M+2", reference_timestamp=reference).tenor == YearMonth(2027, 3)
    with pytest.raises(p.PricingPeriodError):
        resolve("M1", profile(monthly_resolution=None), reference_timestamp=reference)


def test_balance_of_month_excludes_current_day_without_rolling_an_empty_balance():
    period = resolve("BOM", reference_timestamp=utc(2027, 1, 15))
    assert period.start == utc(2027, 1, 16) and period.end == utc(2027, 2, 1)
    assert delivery.get_period_delivery_hours(period) == 384
    empty = resolve("BOM", reference_timestamp=utc(2027, 1, 31))
    assert empty.start == empty.end == utc(2027, 2, 1) and p.is_empty_balance_period(
        empty
    )
    with pytest.raises(p.ZeroTotalWeightError):
        p.calculate_period_weights(empty, ())
    with pytest.raises(p.EmptyPricingPeriodError):
        resolve("BOM", reference_timestamp=utc(2027, 1, 31), empty_policy="raise")


def test_operational_day_boundary_can_precede_the_reference_civil_date():
    selected = profile(day_boundary=time(6))
    period = resolve("TOD", selected, reference_timestamp=utc(2027, 1, 15, 4))
    assert period.start == utc(2027, 1, 14, 6) and period.end == utc(2027, 1, 15, 6)
    remaining = resolve("WD", selected, reference_timestamp=utc(2027, 1, 15, 4))
    assert delivery.get_period_delivery_hours(remaining) == 2


def test_spot_and_weekends_need_actual_product_policies():
    with pytest.raises(p.MissingPeriodContextError):
        resolve("SPOT")
    with pytest.raises(p.MissingPeriodContextError):
        resolve("WE")
    actual = resolve(
        "SPOT",
        profile(spot_policy="calendar_days", spot_lag=2),
        reference_timestamp=utc(2027, 1, 15),
    )
    assert actual.start == utc(2027, 1, 17)
    weekend = resolve(
        "WE", profile(weekend_days=(5, 6)), reference_timestamp=utc(2027, 1, 15)
    )
    assert weekend.start == utc(2027, 1, 16) and weekend.end == utc(2027, 1, 18)


def test_seasons_are_profile_data_and_cross_year_boundaries_are_preserved():
    summer = SeasonDefinition("SYNTHETIC.SUMMER", "Summer", 4, 1, 9, 30, False)
    winter = SeasonDefinition("SYNTHETIC.WINTER", "Winter", 10, 1, 3, 31, True)
    selected = profile(seasons=(summer, winter))
    period = resolve(Season(2027, "Summer", summer), selected)
    assert period.start == utc(2027, 4, 1) and period.end == utc(2027, 10, 1)
    winter_period = resolve(Season(2027, "Winter", winter), selected)
    assert winter_period.end == utc(2028, 4, 1)
    assert len(p.decompose_period(period, frequency="monthly")) == 6
    with pytest.raises(p.MissingPeriodContextError):
        resolve(Season(2027, "Summer", summer))


def test_operational_years_have_explicit_start_and_label_policies():
    definition = p.OperationalYearDefinition("SYNTHETIC.GAS", "gas", 10, 1)
    selected = profile(operational_years=(definition,))
    period = resolve(GasYear(2027), selected)
    assert period.start == utc(2027, 10, 1) and period.end == utc(2028, 10, 1)
    end_named = replace(definition, year_label_policy="end_year")
    ended = resolve(GasYear(2028), profile(operational_years=(end_named,)))
    assert (period.start, period.end) == (ended.start, ended.end)
    with pytest.raises(p.MissingPeriodContextError):
        resolve(GasYear(2027))


def test_temporal_union_keeps_gaps_and_contractual_composition_keeps_multiplicity():
    january = resolve(YearMonth(2027, 1))
    march = resolve(YearMonth(2027, 3))
    union = p.union_periods(january, march)
    assert len(union.eligible_intervals) == 2 and not union.eligible_intervals.contains(
        utc(2027, 2, 15)
    )
    composition = p.compose_period((january, january))
    assert len(composition.obligations) == 2
    assert p.get_period_duration(composition.temporal_union) == p.get_period_duration(
        january
    )
    empty = p.intersect_periods(january, march)
    assert empty.eligible_intervals.is_empty()


@pytest.mark.parametrize(("left", "right"), [(1, 1), (1, 2), (1, 3), (2, 2), (2, 3)])
def test_set_duration_invariants(left, right):
    first = resolve(CustomTenor(date(2027, 1, left), date(2027, 1, left + 3)))
    second = resolve(CustomTenor(date(2027, 1, right), date(2027, 1, right + 3)))
    assert p.get_period_duration(
        p.union_periods(first, second)
    ) == p.get_period_duration(first) + p.get_period_duration(
        second
    ) - p.get_period_overlap(first, second)
    assert p.get_period_duration(
        p.subtract_periods(first, second)
    ) == p.get_period_duration(first) - p.get_period_overlap(first, second)


def test_partial_month_decomposition_never_expands_the_original_period():
    parent = resolve(CustomTenor(date(2027, 1, 15), date(2027, 4, 10)))
    parts = p.decompose_period(parent)
    assert len(parts) == 4 and tuple(v.is_partial for v in parts) == (
        True,
        False,
        False,
        True,
    )
    assert parts[0].start == parent.start and parts[-1].end == parent.end
    assert parts[1].tenor == YearMonth(2027, 2)
    full = p.decompose_period(parent, partial_policy="full_only")
    assert (
        len(full.components) == 2 and len(full.residuals) == 2 and not full.is_complete
    )
    with pytest.raises(p.InvalidPartitionError):
        p.decompose_period(parent, partial_policy="reject")


def test_calendar_days_and_elapsed_hours_give_distinct_london_quarter_weights():
    parent = resolve(YearQuarter(2027, 1), profile(timezone="Europe/London"))
    months = p.decompose_period(parent)
    days = p.calculate_period_weights(parent, months, "calendar_days")
    hours = p.calculate_period_weights(parent, months, "delivery_hours")
    assert tuple(w.raw_weight for w in days.component_weights) == tuple(
        map(D, (31, 28, 31))
    )
    assert tuple(w.raw_weight for w in hours.component_weights) == tuple(
        map(D, (744, 672, 743))
    )
    assert p.validate_period_weights(days) and p.validate_period_weights(hours)
    assert (
        days.component_weights[0].normalised_weight
        != hours.component_weights[0].normalised_weight
    )


def test_missing_components_do_not_get_silently_renormalised():
    parent = resolve(YearQuarter(2027, 1))
    parts = p.decompose_period(parent)
    with pytest.raises(p.MissingComponentError):
        p.calculate_period_weights(parent, parts[:2], "calendar_days")
    partial = p.calculate_period_weights(
        parent, parts[:2], "calendar_days", require_complete=False
    )
    assert not partial.is_complete and partial.warnings
    assert sum(w.normalised_weight for w in partial.component_weights) < 1
    assert partial.normalisation_raw_weight == 90
    assert p.validate_period_weights(partial)
    with pytest.raises(p.OverlappingComponentsError):
        p.calculate_period_weights(parent, (parts[0], parts[0]), "calendar_days")


def test_baseload_peakload_and_offpeak_form_an_explicit_partition():
    tenor = CustomTenor(date(2027, 1, 4), date(2027, 1, 11))
    base = resolve(tenor)
    peak_profile = p.DeliveryProfile(
        "SYNTHETIC.PEAK",
        kind="peakload",
        weekdays=(0, 1, 2, 3, 4),
        time_windows=((time(8), time(20)),),
    )
    peak = resolve(tenor, profile(delivery_profile=peak_profile))
    off = resolve(
        tenor,
        profile(
            delivery_profile=replace(
                peak_profile, profile_id="SYNTHETIC.OFFPEAK", kind="offpeak"
            )
        ),
    )
    assert delivery.get_period_delivery_hours(base) == 168
    assert (
        delivery.get_period_delivery_hours(peak) == 60
        and delivery.get_period_delivery_hours(off) == 108
    )
    assert peak.eligible_intervals.intersection(off.eligible_intervals).is_empty()
    assert (
        peak.eligible_intervals.union(off.eligible_intervals) == base.eligible_intervals
    )


@pytest.mark.parametrize(("day", "expected"), [(28, 23), (31, 25)])
def test_dst_day_hourly_materialisation_preserves_actual_instants(day, expected):
    month = 3 if expected == 23 else 10
    period = resolve(
        CustomTenor(date(2027, month, day), date(2027, month, day) + timedelta(days=1)),
        profile(timezone="Europe/London"),
    )
    intervals = delivery.get_period_delivery_intervals(
        period, resolution=timedelta(hours=1), materialise=True
    )
    assert len(intervals) == expected and len({i.start for i in intervals}) == expected
    assert sum((i.duration for i in intervals), timedelta()) == timedelta(
        hours=expected
    )


def test_fixed_offset_clock_does_not_inherit_london_dst():
    period = resolve(
        YearMonth(2027, 3), profile(timezone="Europe/London", fixed_offset=timedelta(0))
    )
    assert delivery.get_period_delivery_hours(period) == 744


def test_elapsed_and_remaining_measures_are_additive():
    parent = resolve(YearMonth(2027, 3), profile(timezone="Europe/London"))
    point = utc(2027, 3, 15, 12)
    elapsed, remaining = p.split_period_as_of(parent, point)
    assert elapsed.eligible_intervals.intersection(
        remaining.eligible_intervals
    ).is_empty()
    assert p.get_period_duration(elapsed) + p.get_period_duration(
        remaining
    ) == p.get_period_duration(parent)
    assert 0 < p.calculate_period_completion_ratio(parent, point) < 1


def test_atomic_grid_and_aggregation_matrix_expose_temporal_dependencies():
    selected = profile()
    months = tuple(resolve(YearMonth(2027, m), selected) for m in (1, 2, 3))
    quarter = resolve(YearQuarter(2027, 1), selected)
    grid = p.build_atomic_period_grid(
        (*months, quarter), resolution=p.PeriodType.MONTHLY
    )
    matrix = p.build_period_aggregation_matrix(
        (*months, quarter), grid, weighting_method="calendar_days"
    )
    assert matrix.shape == (4, 3)
    assert matrix.values[0] == (D(1), D(0), D(0))
    assert (
        matrix.values[3][0] > matrix.values[3][1]
        and matrix.values[3][0] == matrix.values[3][2]
    )
    assert p.validate_aggregation_matrix(matrix)
    with pytest.raises(p.MissingComponentError):
        p.build_period_aggregation_matrix(
            (quarter,), grid[:2], weighting_method="calendar_days"
        )


def test_quantity_weighting_uses_declared_amounts_not_duration():
    quarter = resolve(YearQuarter(2027, 1))
    months = p.decompose_period(quarter)
    quantities = tuple(
        p.QuantityInterval(
            TimeInterval(m.start, m.end),
            amount,
            "tonne",
            published_at=utc(day=1),
            recorded_at=utc(day=1),
        )
        for m, amount in zip(months, (100, 150, 250))
    )
    weights = p.calculate_period_weights(
        quarter, months, "contractual_quantity", quantities=quantities
    )
    assert weights.total_raw_weight == 500
    assert tuple(w.normalised_weight for w in weights.component_weights) == (
        D(".2"),
        D(".3"),
        D(".5"),
    )
    with pytest.raises(p.InvalidPeriodWeightError):
        p.calculate_period_weights(
            quarter,
            p.split_into_days(quarter),
            "contractual_quantity",
            quantities=quantities,
        )


def test_unavailable_quantity_revisions_never_replace_known_terms():
    month = resolve(YearMonth(2027, 1))
    quantity = p.QuantityInterval(
        TimeInterval(month.start, month.end),
        100,
        "tonne",
        published_at=utc(day=1),
        recorded_at=utc(day=1),
        quantity_id="contract-quantity",
    )
    future = replace(
        quantity, quantity=D(200), published_at=utc(day=10), recorded_at=utc(day=11)
    )
    weight = p.calculate_period_weight(
        month, "contractual_quantity", quantities=(future, quantity)
    )
    assert weight.raw_weight == 100


def test_quantity_per_day_and_per_hour_differ_on_a_dst_day():
    period = resolve(
        CustomTenor(date(2027, 3, 28), date(2027, 3, 29)),
        profile(timezone="Europe/London"),
    )
    daily = p.QuantityInterval(
        TimeInterval(period.start, period.end),
        10,
        "tonne",
        "quantity_per_day",
        published_at=utc(day=1),
        recorded_at=utc(day=1),
    )
    hourly = replace(daily, quantity_basis="quantity_per_hour")
    assert (
        p.calculate_period_weight(
            period, "contractual_quantity", quantities=(daily,)
        ).raw_weight
        == 10
    )
    assert (
        p.calculate_period_weight(
            period, "contractual_quantity", quantities=(hourly,)
        ).raw_weight
        == 230
    )


def test_registry_version_selection_is_historical_and_registration_is_atomic():
    original = profile(version="1")
    amended = profile(version="2", published_at=utc(day=10), recorded_at=utc(day=12))
    registry = p.PeriodRegistry()
    registry.register_many(profiles=(original, amended))
    assert (
        p.get_pricing_period_profile(
            original.profile_id,
            as_of=utc(),
            on_date=date(2027, 1, 1),
            registry=registry,
        )
        == original
    )
    assert (
        p.get_pricing_period_profile(
            original.profile_id,
            as_of=utc(day=12),
            on_date=date(2027, 1, 1),
            registry=registry,
        )
        == amended
    )
    snapshot = registry.snapshot()
    with pytest.raises(p.ConflictingPeriodProfileError):
        registry.register_many(profiles=(original,))
    assert registry.snapshot() is snapshot
    registry.freeze()
    with pytest.raises(p.InvalidPeriodProfileError):
        registry.register_many(profiles=(replace(original, version="3"),))


def test_projection_does_not_become_confirmed_when_calendar_time_passes():
    projected = profile(is_projected=True)
    with pytest.raises(p.HistoricalPeriodCoverageError):
        resolve(YearMonth(2027, 1), projected)
    result = resolve(
        YearMonth(2027, 1), projected, as_of=utc(2028, 1, 1), allow_projected=True
    )
    assert result.is_projected
    with pytest.raises(p.HistoricalPeriodCoverageError):
        p.resolve_pricing_period(
            YearMonth(2027, 1), context=replace(context(), strict=True)
        )


def test_profile_configuration_is_data_only_and_uses_exclusive_season_bounds():
    payload = '{"profile_id":"SYNTHETIC.GAS","timezone":"UTC","verification_status":"synthetic","season_definitions":{"summer":{"start_month":4,"start_day":1,"end_month":10,"end_day":1}},"balance_of_month":{"include_current_delivery_day":false},"weighting_method":"delivery_hours"}'
    selected = p.load_period_profile(
        payload, published_at=utc(day=1), recorded_at=utc(day=1)
    )
    period = resolve(Season(2027, "Summer", selected.seasons[0]), selected)
    assert period.end == utc(2027, 10, 1)
    assert dict(selected.balance_policies)["month"] == "exclude_current"
    with pytest.raises(p.InvalidPeriodProfileError):
        p.load_period_profile('{"profile_id":"x","profile_id":"y"}')
    with pytest.raises(p.InvalidPeriodProfileError):
        p.load_period_profile(
            '{"profile_id":"x","timezone":"UTC","execute":"arbitrary code"}'
        )
    recursive = {"profile_id": "X", "timezone": "UTC"}
    recursive["aliases"] = recursive
    with pytest.raises(p.InvalidPeriodProfileError):
        p.period_profile_from_mapping(recursive)


def test_safe_persistence_preserves_purposes_profiles_intervals_and_weights():
    from commodex.core.calendar.serialisation import dumps, loads

    period = resolve(YearQuarter(2027, 1), profile(timezone="Europe/London"))
    weights = p.calculate_period_weights(
        period, p.decompose_period(period), "delivery_hours"
    )
    assert loads(dumps(period)) == period and loads(dumps(weights)) == weights
    assert p.validate_pricing_period(loads(dumps(period)))


def test_batch_resolution_uses_scalar_semantics_and_preserves_results():
    ctx = context()
    values = [YearMonth(2027, 1), YearQuarter(2027, 1)]
    batch = p.resolve_pricing_periods_batch(values, context=ctx)
    assert tuple(batch) == tuple(
        p.resolve_pricing_period(v, context=ctx) for v in values
    )
    assert p.calculate_delivery_hours_batch(batch) == [D(744), D(2160)]


def test_period_errors_belong_to_the_existing_calendar_hierarchy():
    assert issubclass(p.InvalidPeriodWeightError, CommodityCalendarError)
    assert issubclass(p.MissingQuotationalAnchorError, CommodityCalendarError)
