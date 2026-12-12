"""Regression cases for assessment metadata, provider errors and contractual weights."""

import hashlib
import json
import time as clock
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from commodex.core.calendar import fixing_schedules as fs
from commodex.core.calendar.exceptions import InvalidCalendarPayloadError
from commodex.core.calendar.periods.exceptions import (
    HistoricalPeriodCoverageError,
    InvalidPeriodWeightError,
)
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import UTCTimestamp, YearMonth


def utc(day, hour=0):
    return UTCTimestamp(datetime(2027, 1, day, hour, tzinfo=UTC))


def schedule():
    return fs.generate_monthly_fixing_schedule(
        YearMonth(2027, 1), benchmark_id="PRIMARY", as_of=utc(1)
    )


def observation(
    fixing, *, source="a", value=11, benchmark="PRIMARY", suffix="", published=None
):
    stamp = published or fixing.observation_timestamp
    return fs.PricingObservation(
        source + fixing.fixing_id + suffix,
        fixing.fixing_id,
        benchmark,
        value,
        fixing.observation_timestamp,
        stamp,
        stamp,
        stamp,
        source,
        is_corrected=bool(suffix),
    )


@pytest.mark.parametrize("entry", ["object", "id", "series_id"])
@pytest.mark.parametrize(
    "spec, frequency",
    [
        (spec, frequency)
        for spec in fs.list_assessment_series()
        for frequency in (
            ("daily", "pricing", "weekly")
            if len(spec.publication_weekdays) == 1
            else ("daily", "pricing")
        )
    ],
    ids=lambda value: (
        value.series_id if isinstance(value, fs.AssessmentSeriesSpec) else value
    ),
)
def test_bundled_assessment_dates_clocks_and_provenance(spec, entry, frequency):
    options = (
        {"price_reference": spec}
        if entry == "object"
        else {"price_reference": spec.series_id}
        if entry == "id"
        else {"series_id": spec.series_id, "provider_id": spec.provider_id}
    )
    result = fs.generate_monthly_fixing_schedule(
        YearMonth(2027, 1),
        frequency=frequency,
        weekday=spec.publication_weekdays[0] if frequency == "weekly" else None,
        **options,
    )
    expected = tuple(
        date(2027, 1, day)
        for day in range(1, 32)
        if spec.is_publication_day(date(2027, 1, day))
    )
    assert tuple(f.adjusted_date for f in result.fixings) == expected
    assert result.provenance[-1].source_id == spec.series_id
    assert result.provenance[-1].verification_status == spec.verification_status
    assert result.price_reference.assessment_calendar_id == spec.calendar_id
    for fixing in result.fixings:
        assert (
            fixing.observation_timestamp.to_local(spec.timezone).naive.time()
            == spec.local_publication_time
        )
        assert (
            fixing.expected_publication_timestamp
            == spec.expected_publication_timestamp(fixing.adjusted_date)
        )


@pytest.mark.parametrize("benchmark_id", ["PRIMARY", "FALLBACK"])
def test_source_priority_and_conflicts_apply_to_fallback_and_primary(benchmark_id):
    sched = schedule()
    fixing = sched.fixings[0]
    records = (
        observation(fixing, source="a", benchmark=benchmark_id),
        observation(fixing, source="b", value=22, benchmark=benchmark_id),
    )
    options = {
        "as_of": utc(31, 23),
        "missing_policy": "fallback_assessment",
        "fallback_benchmark_id": "FALLBACK",
    }
    with pytest.raises(
        HistoricalPeriodCoverageError, match="Conflicting pricing sources"
    ):
        fs.partition_fixing_schedule_as_of(sched, records, **options)
    summary = fs.partition_fixing_schedule_as_of(
        sched, records, source_priority=("b", "a"), **options
    )
    assert summary.available_entries[0].observation.value == 22


def test_fallback_ambiguous_corrections_are_rejected():
    sched = schedule()
    fixing = sched.fixings[0]
    records = (
        observation(fixing, benchmark="FALLBACK"),
        observation(fixing, benchmark="FALLBACK", value=22, suffix="correction"),
    )
    with pytest.raises(
        HistoricalPeriodCoverageError, match="Ambiguous observation correction"
    ):
        fs.partition_fixing_schedule_as_of(
            sched,
            records,
            as_of=utc(31, 23),
            missing_policy="fallback_assessment",
            fallback_benchmark_id="FALLBACK",
        )


def test_provider_internal_type_error_propagates_without_retry():
    error = TypeError("internal provider failure")

    class Provider:
        calls = 0

        def get_observations(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise error
            return ()

    provider = Provider()
    with pytest.raises(TypeError) as caught:
        fs.partition_fixing_schedule_as_of(schedule(), provider, as_of=utc(31, 23))
    assert caught.value is error
    assert provider.calls == 1


def test_legacy_provider_requires_explicit_adapter_and_fetches_fallback():
    sched = schedule()
    fixing = sched.fixings[0]

    class Legacy:
        def get_observations(self, benchmark_id, period, as_of):
            return (
                (observation(fixing, benchmark="FALLBACK"),)
                if benchmark_id == "FALLBACK"
                else ()
            )

    with pytest.raises(TypeError):
        fs.partition_fixing_schedule_as_of(sched, Legacy(), as_of=utc(31, 23))
    summary = fs.partition_fixing_schedule_as_of(
        sched,
        fs.LegacyPricingObservationProviderAdapter(Legacy()),
        as_of=utc(31, 23),
        missing_policy="fallback_assessment",
        fallback_benchmark_id="FALLBACK",
    )
    assert summary.available_count == 1


def test_total_weight_validation_survives_serialisation():
    sched = schedule()
    assert loads(dumps(sched)) == sched
    with pytest.raises(InvalidPeriodWeightError, match="Total schedule weight"):
        replace(sched, total_weight=42)
    payload = json.loads(dumps(sched))

    def corrupt(value):
        if isinstance(value, dict):
            if "total_weight" in value:
                value["total_weight"] = 42
                return True
            return any(corrupt(v) for v in value.values())
        if isinstance(value, list):
            return any(corrupt(v) for v in value)
        return False

    assert corrupt(payload)
    body = {key: payload[key] for key in ("schema_version", "context", "value")}
    payload["content_hash"] = hashlib.sha256(
        json.dumps(
            body,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    with pytest.raises(InvalidCalendarPayloadError) as caught:
        loads(json.dumps(payload))
    assert isinstance(caught.value.__cause__, InvalidPeriodWeightError)


def test_long_strip_with_sources_and_corrections_reports_resolution_time():
    # Real fixing resolver workload: ten years, three sources and two revisions per fixing.
    first = utc(1)
    fixings = tuple(
        fs.ScheduledFixing(
            str(i), "PRIMARY", UTCTimestamp(first.value + timedelta(days=i))
        )
        for i in range(3650)
    )
    sched = fs.FixingSchedule("strip", "period", "PRIMARY", fixings, first)
    records = tuple(
        observation(
            f,
            source=source,
            value=value,
            suffix=suffix,
            published=UTCTimestamp(
                f.observation_timestamp.value + timedelta(hours=lag)
            ),
        )
        for f in fixings
        for source in ("a", "b", "c")
        for value, suffix, lag in ((11, "", 0), (22, "corrected", 1))
    )
    started = clock.perf_counter()
    result = fs.get_period_observation_schedule_as_of(
        sched,
        records,
        None,
        UTCTimestamp(first.value + timedelta(days=3651)),
        source_priority=("c", "b", "a"),
    )
    elapsed = clock.perf_counter() - started
    print(
        f"fixing resolver: {len(fixings)} fixings, {len(records)} observations, {elapsed:.3f}s"
    )
    assert len(result.results) == len(fixings)
    assert all(
        r.observation.source_id == "c" and r.observation.value == Decimal(22)
        for r in result.results
    )
    assert elapsed < 10
