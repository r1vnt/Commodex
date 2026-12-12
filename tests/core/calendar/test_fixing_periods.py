from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar import fixing_schedules as f
from commodex.core.calendar import pricing_periods as p
from commodex.core.calendar.lifecycle.types import EventReference, ExternalEventRecord
from commodex.core.calendar.types import UTCTimestamp, YearMonth


def utc(year=2026, month=12, day=5, hour=0, minute=0):
    return UTCTimestamp(datetime(year, month, day, hour, minute, tzinfo=UTC))


def context(**options):
    profile = p.PricingPeriodProfile(
        "SYNTHETIC.FIXING",
        "UTC",
        published_at=utc(day=1),
        recorded_at=utc(day=1),
        monthly_resolution="calendar",
        default_weighting_method="fixing_count",
        verification_status="synthetic",
    )
    values = {
        "reference_timestamp": utc(),
        "as_of": utc(),
        "period_profile": profile,
        "strict": False,
        "benchmark_id": "SYNTHETIC.BENCHMARK",
    }
    values.update(options)
    return p.PricingPeriodContext(**values)


def period(**options):
    return p.resolve_pricing_period(YearMonth(2027, 1), context=context(**options))


def schedule(parent):
    dates = tuple(
        utc(2027, 1, day, 16)
        for day in range(4, 30)
        if date(2027, 1, day).weekday() < 5
    )
    return f.generate_fixing_schedule(
        parent, frequency="explicit", explicit=dates, publication_lag=timedelta(hours=1)
    )


def observation(
    fixing, index, *, value="50", delay=timedelta(hours=1), corrected=False
):
    return f.PricingObservation(
        f"obs-{index}",
        fixing.fixing_id,
        fixing.benchmark_id,
        Decimal(value),
        fixing.observation_timestamp,
        fixing.observation_timestamp + delay,
        fixing.observation_timestamp + delay,
        fixing.observation_timestamp + delay,
        "synthetic-provider",
        is_corrected=corrected,
    )


def test_elapsed_fixings_are_not_automatically_known_prices():
    parent = period()
    contract = schedule(parent)
    assert len(contract.fixings) == 20
    observations = tuple(
        observation(fixing, index) for index, fixing in enumerate(contract.fixings[:8])
    )
    provider = f.InMemoryPricingObservationProvider(observations)
    before = f.get_period_observation_schedule_as_of(
        contract, provider, parent, utc(2027, 1, 13, 16, 30)
    )
    after = f.get_period_observation_schedule_as_of(
        contract, provider, parent, utc(2027, 1, 13, 18)
    )
    assert (
        len(f.get_elapsed_pricing_observations(contract, utc(2027, 1, 13, 16, 30))) == 8
    )
    assert len(f.get_known_pricing_observations(before)) == 7
    assert len(f.get_known_pricing_observations(after)) == 8
    assert before.results[7].status == f.FixingStatus.ELAPSED
    assert (
        len(f.get_remaining_pricing_observations(contract, utc(2027, 1, 13, 18))) == 12
    )
    weights = p.calculate_period_weights(
        parent, p.split_into_days(parent), "fixing_count", fixings=contract
    )
    assert weights.total_raw_weight == 20


def test_corrections_use_publication_reception_and_system_recording_cutoffs():
    parent = period()
    contract = schedule(parent)
    first = contract.fixings[0]
    initial = observation(first, 1)
    corrected = replace(
        initial,
        observation_id="correction",
        value=Decimal(60),
        published_at=utc(2027, 1, 5, 10),
        received_at=utc(2027, 1, 5, 11),
        recorded_at=utc(2027, 1, 5, 12),
        is_corrected=True,
    )
    provider = f.InMemoryPricingObservationProvider((corrected, initial))
    before = f.get_period_observation_schedule_as_of(
        contract, provider, parent, utc(2027, 1, 5, 11)
    )
    after = f.get_period_observation_schedule_as_of(
        contract, provider, parent, utc(2027, 1, 5, 13)
    )
    assert (
        before.results[0].observation.value == 50
        and after.results[0].observation.value == 60
    )
    assert after.results[0].status == f.FixingStatus.CORRECTED


def test_missing_fixings_stay_in_contractual_denominator_unless_exclusion_is_authorised():
    parent = period()
    contract = schedule(parent)
    provider = f.InMemoryPricingObservationProvider(())
    result = f.get_period_observation_schedule_as_of(
        contract,
        provider,
        parent,
        utc(2027, 1, 4, 18),
        missing_policy="mark_unavailable",
    )
    assert (
        result.results[0].status == f.FixingStatus.UNAVAILABLE
        and len(result.fixings) == 20
    )
    with pytest.raises(p.MissingPeriodContextError):
        f.get_period_observation_schedule_as_of(
            contract,
            provider,
            parent,
            utc(2027, 1, 4, 18),
            missing_policy="exclude_and_renormalise",
        )
    authorised = f.get_period_observation_schedule_as_of(
        contract,
        provider,
        parent,
        utc(2027, 1, 4, 18),
        missing_policy="exclude_and_renormalise",
        authorised_substitution=True,
    )
    assert (
        len(authorised.fixings) == 20
        and len(authorised.effective_fixings) == 19
        and authorised.warnings
    )


def test_pricing_day_measure_is_additive_for_multiple_intraday_fixings():
    parent = period()
    times = tuple(utc(2027, 1, day, hour) for day in (4, 5) for hour in (8, 16))
    contract = f.generate_fixing_schedule(parent, frequency="explicit", explicit=times)
    hourly = p.split_into_hours(parent)
    weights = p.calculate_period_weights(
        parent, hourly, "pricing_days", fixings=contract
    )
    assert weights.total_raw_weight == 2
    positive = tuple(
        w.normalised_weight for w in weights.component_weights if w.raw_weight
    )
    assert positive == (Decimal(".25"),) * 4
    assert p.validate_period_weights(weights)


def test_fixing_clocks_are_contract_specific_and_not_inferred_from_session_close():
    with pytest.raises(p.MissingPeriodContextError):
        f.generate_fixing_schedule(period(), frequency="calendar")
    contract = f.generate_fixing_schedule(
        period(), frequency="calendar", local_times=(time(9), time(15))
    )
    assert len(contract.fixings) == 62


def test_quotational_period_uses_cargo_anchor_without_changing_delivery_month():
    anchor = ExternalEventRecord(
        "bill-of-lading", date(2027, 3, 15), utc(2027, 3, 15), utc(2027, 3, 15)
    )
    ctx = context(
        commodity_id="SYNTHETIC.CONCENTRATE",
        events={"bill-of-lading": anchor},
        reference_timestamp=utc(2027, 3, 16),
        as_of=utc(2027, 3, 16),
    )
    spec = p.QuotationalPeriodSpec(
        "SYNTHETIC.QP",
        "SYNTHETIC.CONCENTRATE",
        "SYNTHETIC.BENCHMARK",
        EventReference(
            "EXTERNAL", relationship="external", external_key="bill-of-lading"
        ),
        period_offset=3,
        published_at=utc(day=1),
        recorded_at=utc(day=1),
    )
    quoted = p.resolve_quotational_period(spec, context=ctx)
    assert (
        quoted.tenor == YearMonth(2027, 6)
        and quoted.purpose == p.PeriodPurpose.QUOTATIONAL
    )
    assert anchor.value == date(2027, 3, 15)
    with pytest.raises(p.MissingQuotationalAnchorError):
        p.resolve_quotational_period(
            spec, context=context(commodity_id=spec.commodity_id)
        )


def test_optional_quotational_period_requires_an_external_information_dated_election():
    anchor = ExternalEventRecord(
        "arrival", date(2027, 3, 1), utc(2027, 3, 1), utc(2027, 3, 1)
    )
    ctx = context(
        commodity_id="SYNTHETIC.CARGO",
        events={"arrival": anchor},
        reference_timestamp=utc(2027, 3, 20),
        as_of=utc(2027, 3, 20),
    )
    spec = p.QuotationalPeriodSpec(
        "OPTIONS.QP",
        "SYNTHETIC.CARGO",
        "SYNTHETIC.BENCHMARK",
        EventReference("EXTERNAL", relationship="external", external_key="arrival"),
        alternative_offsets=(1, 2, 3),
        published_at=utc(day=1),
        recorded_at=utc(day=1),
    )
    candidates = p.get_quotational_period_candidates(spec, context=ctx)
    assert tuple(c.tenor for c in candidates) == tuple(
        YearMonth(2027, m) for m in (4, 5, 6)
    )
    with pytest.raises(p.UnresolvedPeriodElectionError):
        p.resolve_quotational_period(spec, context=ctx)
    elected = p.PeriodElection(
        "election",
        spec.specification_id,
        candidates[1].period_id,
        utc(2027, 3, 3),
        utc(2027, 3, 3),
    )
    result = p.resolve_quotational_period(spec, context=ctx, election=elected)
    assert result.tenor == YearMonth(2027, 5)
    with pytest.raises(p.UnresolvedPeriodElectionError):
        p.resolve_quotational_period(
            spec, context=ctx, election=replace(elected, published_at=utc(2027, 3, 25))
        )


def test_fixing_and_observation_results_are_data_only_serialisable():
    from commodex.core.calendar.serialisation import dumps, loads

    parent = period()
    contract = schedule(parent)
    provider = f.InMemoryPricingObservationProvider(
        (observation(contract.fixings[0], 1),)
    )
    result = f.get_period_observation_schedule_as_of(
        contract, provider, parent, utc(2027, 1, 4, 18)
    )
    assert loads(dumps(contract)) == contract and loads(dumps(result)) == result
