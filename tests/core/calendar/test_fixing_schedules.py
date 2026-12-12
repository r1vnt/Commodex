"""Unit tests for commodex.core.calendar.fixing_schedules and periods.fixings."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from commodex.core.calendar import delivery_periods as delivery
from commodex.core.calendar import fixing_schedules as fs
from commodex.core.calendar import pricing_periods as pp
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.periods.types import QuantityInterval
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import (
    TimeInterval,
    UTCTimestamp,
    YearMonth,
)


def _utc(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0
) -> UTCTimestamp:
    return UTCTimestamp(datetime(year, month, day, hour, minute, tzinfo=UTC))


def _obs(
    fixing: fs.ScheduledFixing,
    idx: int,
    *,
    value: str = "75",
    published_at: UTCTimestamp | None = None,
    received_at: UTCTimestamp | None = None,
    recorded_at: UTCTimestamp | None = None,
    corrected: bool = False,
    preliminary: bool = False,
    benchmark_id: str | None = None,
    fixing_id: str | None = None,
    obs_id: str | None = None,
) -> fs.PricingObservation:
    pub = (
        published_at
        or fixing.expected_publication_timestamp
        or fixing.observation_timestamp
    )
    rec = received_at or pub
    recd = recorded_at or max(pub, rec)
    return fs.PricingObservation(
        observation_id=obs_id or f"obs-{idx}",
        fixing_id=fixing_id or fixing.fixing_id,
        benchmark_id=benchmark_id or fixing.benchmark_id,
        value=Decimal(value),
        observation_timestamp=fixing.observation_timestamp,
        published_at=pub,
        received_at=rec,
        recorded_at=recd,
        source_id="synthetic-pra-feed",
        is_corrected=corrected,
        is_preliminary=preliminary,
    )


class TestMonthlyEqualScheduleAndPartialAsOfStates:
    def test_monthly_22_observations_partial_as_of_states_and_denominators(self):
        # April 2027 has 22 weekday (Mon-Fri) business days; no extra holidays -> 22 observations
        cal = BusinessDayCalendar()
        schedule = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 4),
            frequency="daily",
            benchmark_id="SYNTH.BRENT.M1",
            calendar=cal,
            holiday_treatment=fs.HolidayTreatment.SKIP,
            local_publication_time=time(16, 30),
            timezone="UTC",
            publication_lag=timedelta(minutes=30),  # expected publication at 17:00 UTC
            weighting_basis=fs.FixingWeightingBasis.EQUAL,
        )
        assert schedule.observation_count == 22
        assert schedule.contractual_total_weight == Decimal(22)
        expected_share = Decimal(1) / Decimal(22)
        for fix in schedule.fixings:
            assert abs(fix.normalised_weight - expected_share) < Decimal("1e-28")
            assert fix.scheduled_date == fix.adjusted_date
            assert fix.expected_publication_timestamp == UTCTimestamp(
                datetime(
                    fix.adjusted_date.year,
                    fix.adjusted_date.month,
                    fix.adjusted_date.day,
                    17,
                    0,
                    tzinfo=UTC,
                )
            )

        # Valuation cutoff right after fixing #17's expected publication (17:05 UTC):
        # Supply first 15 prices; #16 and #17 are Due, awaiting data; #18..#22 (5) are Scheduled.
        cutoff = UTCTimestamp(
            schedule.fixings[16].expected_publication_timestamp.value
            + timedelta(minutes=5)
        )
        observations = tuple(
            _obs(fix, i, value="88") for i, fix in enumerate(schedule.fixings[:15])
        )
        provider = fs.InMemoryPricingObservationProvider(observations)

        summary = fs.partition_fixing_schedule_as_of(schedule, provider, as_of=cutoff)
        assert summary.total_count == 22
        assert summary.available_count == 15
        assert summary.due_count == 2
        assert summary.scheduled_count == 5
        assert summary.outstanding_count == 7

        assert abs(summary.fixed_weight_share - Decimal(15) / Decimal(22)) < Decimal(
            "1e-28"
        )
        assert abs(summary.due_weight_share - Decimal(2) / Decimal(22)) < Decimal(
            "1e-28"
        )
        assert abs(summary.scheduled_weight_share - Decimal(5) / Decimal(22)) < Decimal(
            "1e-28"
        )
        assert abs(
            summary.outstanding_weight_share - Decimal(7) / Decimal(22)
        ) < Decimal("1e-28")

        # Full contractual denominator (15/22 * 88 = 60) vs distinct interim mean of fixed observations (88)
        assert abs(summary.fixed_weighted_contribution - Decimal(60)) < Decimal("1e-20")
        assert summary.interim_average_of_available == Decimal(88)

        assert all(
            e.state == fs.FixingAvailabilityState.AVAILABLE
            for e in summary.available_entries
        )
        assert all(
            e.state == fs.FixingAvailabilityState.DUE_AWAITING_DATA
            for e in summary.due_entries
        )
        assert all(
            e.state == fs.FixingAvailabilityState.SCHEDULED
            for e in summary.scheduled_entries
        )
        assert (
            fs.FixingAvailabilityState.DUE_AWAITING_DATA.label == "Due, awaiting data"
        )

        # Without supplied observations, calendar alone distinguishes Due (17) vs Scheduled (5)
        cal_only = fs.partition_fixing_schedule_as_of(schedule, None, as_of=cutoff)
        assert cal_only.available_count == 0
        assert cal_only.due_count == 17
        assert cal_only.scheduled_count == 5
        assert cal_only.interim_average_of_available is None

    def test_late_observation_and_correction_after_valuation_as_of(self):
        cal = BusinessDayCalendar(
            holidays=frozenset({date(2027, 1, 1), date(2027, 1, 18)})
        )
        schedule = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 1),
            frequency="daily",
            benchmark_id="SYNTH.GAS.DA",
            calendar=cal,
            holiday_treatment=fs.HolidayTreatment.SKIP,
            local_publication_time=time(17, 0),
            timezone="Europe/London",
            publication_lag=timedelta(hours=1),
        )
        # Holidays Jan 1 and Jan 18 skipped -> 19 business days in Jan 2027
        dates = {f.scheduled_date for f in schedule.fixings}
        assert date(2027, 1, 1) not in dates and date(2027, 1, 18) not in dates
        assert schedule.observation_count == 19

        f0, f1 = schedule.fixings[:2]
        # f0 published on time (18:00 London = 18:00 UTC in Jan); f1 arrives LATE at 20:00 UTC;
        # f0 also receives a correction published LATER on Jan 6 at 10:00 UTC.
        obs0_orig = _obs(f0, 0, value="30", obs_id="obs0-v1")
        obs0_corr = _obs(
            f0,
            0,
            value="33",
            obs_id="obs0-v2-corr",
            published_at=_utc(2027, 1, 6, 10),
            received_at=_utc(2027, 1, 6, 10),
            recorded_at=_utc(2027, 1, 6, 10),
            corrected=True,
        )
        obs1_late = _obs(
            f1,
            1,
            value="40",
            obs_id="obs1-late",
            published_at=_utc(2027, 1, 5, 20),
            received_at=_utc(2027, 1, 5, 20),
            recorded_at=_utc(2027, 1, 5, 20),
        )
        provider = fs.InMemoryPricingObservationProvider(
            (obs0_orig, obs0_corr, obs1_late)
        )

        # As of Jan 5 18:30 UTC: f0 available (30), f1 Due awaiting data (expected 18:00), f2.. scheduled
        t_before_late = _utc(2027, 1, 5, 18, 30)
        s1 = fs.partition_fixing_schedule_as_of(schedule, provider, as_of=t_before_late)
        assert s1.available_count == 1
        assert s1.due_count == 1
        assert s1.due_fixings[0].fixing_id == f1.fixing_id
        assert s1.available_entries[0].observation.value == Decimal(30)

        # As of Jan 5 21:00 UTC: f1 late price (40) is now available; f0 is STILL 30 (correction on Jan 6 excluded)
        t_after_late = _utc(2027, 1, 5, 21, 0)
        s2 = fs.partition_fixing_schedule_as_of(schedule, provider, as_of=t_after_late)
        assert s2.available_count == 2
        assert s2.due_count == 0
        assert [e.observation.value for e in s2.available_entries] == [
            Decimal(30),
            Decimal(40),
        ]

        # As of Jan 6 12:00 UTC: correction (33) applies unless accept_corrections=False
        t_after_corr = _utc(2027, 1, 6, 12, 0)
        s3 = fs.partition_fixing_schedule_as_of(schedule, provider, as_of=t_after_corr)
        assert s3.available_entries[0].observation.value == Decimal(33)
        assert s3.available_entries[0].status == fs.FixingStatus.CORRECTED

        s3_no_corr = fs.partition_fixing_schedule_as_of(
            schedule, provider, as_of=t_after_corr, accept_corrections=False
        )
        assert s3_no_corr.available_entries[0].observation.value == Decimal(30)


class TestHolidayRollingCollisionAndWeights:
    def test_holiday_rolling_retains_scheduled_and_adjusted_dates_and_handles_collisions(
        self,
    ):
        # Mon May 3 2027 is holiday -> explicit scheduled dates Apr 30 (Fri), May 3 (Mon holiday), May 4 (Tue)
        # Or consecutive holiday rolling: Sun May 2 & Mon May 3 both roll FOLLOWING to Tue May 4.
        cal = BusinessDayCalendar(holidays=frozenset({date(2027, 5, 3)}))
        explicit_days = (date(2027, 5, 2), date(2027, 5, 3), date(2027, 5, 4))

        # KEEP_BOTH: two rolled dates (May 2, May 3) + original May 4 -> 3 entries sharing adjusted_date May 4
        sched_keep = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 5),
            frequency="explicit",
            explicit=explicit_days,
            benchmark_id="PLATTS.PCAAS00",
            calendar=cal,
            holiday_treatment=fs.HolidayTreatment.FOLLOWING,
            collision_policy=fs.HolidayCollisionPolicy.KEEP_BOTH,
            local_publication_time=time(16, 30),
        )
        assert sched_keep.observation_count == 3
        assert [f.scheduled_date for f in sched_keep.fixings] == list(explicit_days)
        assert all(f.adjusted_date == date(2027, 5, 4) for f in sched_keep.fixings)
        assert all(f.weight == Decimal(1) for f in sched_keep.fixings)

        # Single assessment observation on May 4 matches all 3 when allow_series_matching=True
        single_assessment = fs.PricingObservation(
            "may4-obs",
            "EXTERNAL_SERIES:2027-05-04",
            "PLATTS.PCAAS00",
            Decimal(75),
            sched_keep.fixings[0].observation_timestamp,
            _utc(2027, 5, 4, 17),
            _utc(2027, 5, 4, 17),
            _utc(2027, 5, 4, 17),
            "platts-feed",
        )
        res_keep = fs.partition_fixing_schedule_as_of(
            sched_keep,
            (single_assessment,),
            as_of=_utc(2027, 5, 5),
            allow_series_matching=True,
        )
        assert res_keep.available_count == 3
        assert res_keep.fixed_weighted_contribution == Decimal(75)

        # MERGE: deduplicates identical adjusted observation into one weighted observation (weight=3, preserving all 3 dates)
        sched_merge = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 5),
            frequency="explicit",
            explicit=explicit_days,
            benchmark_id="PLATTS.PCAAS00",
            calendar=cal,
            holiday_treatment=fs.HolidayTreatment.FOLLOWING,
            collision_policy=fs.HolidayCollisionPolicy.MERGE,
            local_publication_time=time(16, 30),
        )
        assert sched_merge.observation_count == 1
        assert sched_merge.fixings[0].weight == Decimal(3)
        assert sched_merge.fixings[0].rolled_from_dates == explicit_days

        # COLLAPSE_EQUAL: collapses into single observation with weight 1
        sched_collapse = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 5),
            frequency="explicit",
            explicit=explicit_days,
            benchmark_id="PLATTS.PCAAS00",
            calendar=cal,
            holiday_treatment=fs.HolidayTreatment.FOLLOWING,
            collision_policy=fs.HolidayCollisionPolicy.COLLAPSE_EQUAL,
            local_publication_time=time(16, 30),
        )
        assert sched_collapse.observation_count == 1
        assert sched_collapse.fixings[0].weight == Decimal(1)

    def test_unequal_volume_and_day_count_weights_diverge_from_counts(self):
        cal = BusinessDayCalendar()
        explicit_days = (date(2027, 6, 1), date(2027, 6, 15))
        # Physical delivery-linked volume weights (800 vs 200) -> 1 of 2 observations = 50% count, 80% weight!
        q1 = QuantityInterval(
            TimeInterval(_utc(2027, 6, 1), _utc(2027, 6, 2)), Decimal(800), "MWh"
        )
        q2 = QuantityInterval(
            TimeInterval(_utc(2027, 6, 15), _utc(2027, 6, 16)), Decimal(200), "MWh"
        )
        sched = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 6),
            frequency="explicit",
            explicit=explicit_days,
            benchmark_id="ARGUS.POWER",
            calendar=cal,
            local_publication_time=time(16, 0),
            weighting_basis=fs.FixingWeightingBasis.VOLUME,
            weights=(q1, q2),
        )
        assert sched.contractual_total_weight == Decimal(1000)
        assert sched.fixings[0].normalised_weight == Decimal("0.8")
        assert sched.fixings[1].normalised_weight == Decimal("0.2")

        obs0 = _obs(sched.fixings[0], 0, value="100")
        summary = fs.partition_fixing_schedule_as_of(
            sched, (obs0,), as_of=_utc(2027, 6, 16)
        )
        assert summary.available_count == 1 and summary.due_count == 1
        assert summary.fixed_weight_share == Decimal("0.8")
        assert summary.outstanding_weight_share == Decimal("0.2")
        assert summary.fixed_weighted_contribution == Decimal(80)
        assert summary.interim_average_of_available == Decimal(100)

        # Day-count weights (Jun 1..Jun 15 = 14 days, Jun 15..Jul 1 = 16 days -> 14/30 and 16/30)
        sched_dc = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 6),
            frequency="explicit",
            explicit=explicit_days,
            benchmark_id="ARGUS.POWER",
            calendar=cal,
            local_publication_time=time(16, 0),
            weighting_basis=fs.FixingWeightingBasis.DAY_COUNT,
        )
        assert sched_dc.contractual_total_weight == Decimal(30)
        assert sched_dc.fixings[0].weight == Decimal(14)
        assert sched_dc.fixings[1].weight == Decimal(16)


class TestPRASeriesFallbackDeliverySeparationAndSerialisation:
    def test_pra_series_calendars_keyed_by_provider_and_series_with_lag_and_fallback(
        self,
    ):
        brent = fs.get_assessment_series("PLATTS.DATED_BRENT", provider_id="PLATTS")
        jkm = fs.get_assessment_series("PLATTS.JKM_DES", provider_id="PLATTS")
        argus_fr = fs.get_assessment_series("ARGUS.FREIGHT_WEEKLY", provider_id="ARGUS")
        icis = fs.get_assessment_series("ICIS.TTF_HEREN", provider_id="ICIS")
        fm = fs.get_assessment_series(
            "FASTMARKETS.LITHIUM_WEEKLY", provider_id="FASTMARKETS"
        )

        # Same organisation (Platts) uses distinct timezones/schedules per series
        assert brent.timezone == "Europe/London"
        assert jkm.timezone == "Asia/Singapore"
        assert len(fs.list_provider_series("PLATTS")) >= 2
        assert argus_fr.publication_weekdays == (4,)
        assert fm.publication_weekdays == (3,)
        assert icis.provider_id == "ICIS"

        # Monthly swap: Jan 2027 delivery separates cleanly from weekly fixing schedule + fallback assessment
        prof = pp.PricingPeriodProfile(
            "SYNTH.DELIVERY",
            "UTC",
            published_at=_utc(2026, 12, 1),
            recorded_at=_utc(2026, 12, 1),
            monthly_resolution="calendar",
            verification_status="synthetic",
        )
        deliv = delivery.resolve_delivery_period(
            YearMonth(2027, 1),
            profile=prof,
            reference_timestamp=_utc(2026, 12, 5),
            as_of=_utc(2026, 12, 5),
            strict=False,
        )
        assert deliv.purpose.value == "delivery"
        sched = fs.generate_monthly_fixing_schedule(
            YearMonth(2027, 1),
            frequency="weekly",
            weekday=4,
            price_reference=argus_fr,
            publication_lag_days=1,
            local_publication_time=time(17, 30),
        )
        assert all(f.scheduled_date.weekday() == 4 for f in sched.fixings)
        assert sched.price_reference.series_id == "ARGUS.FREIGHT_WEEKLY"
        assert (
            sched.fixings[0].expected_publication_timestamp
            > sched.fixings[0].observation_timestamp
        )

        # Test fallback assessment when primary fixing is missing at cutoff
        fb_obs = _obs(
            sched.fixings[0],
            99,
            value="55",
            benchmark_id="FALLBACK.BM",
            fixing_id="FB-0",
        )
        fb_res = fs.partition_fixing_schedule_as_of(
            sched,
            (fb_obs,),
            as_of=_utc(2027, 1, 10),
            missing_policy="fallback_assessment",
            fallback_benchmark_id="FALLBACK.BM",
        )
        assert fb_res.available_entries[0].status == fs.FixingStatus.SUBSTITUTED
        assert fb_res.available_entries[0].observation.value == Decimal(55)
        assert fb_res.available_entries[0].substituted_from == "FALLBACK.BM"

        # Data-only serialisation roundtrip for schedule and summary
        raw_res = fs.get_period_observation_schedule_as_of(
            sched,
            (fb_obs,),
            None,
            _utc(2027, 1, 10),
            missing_policy="fallback_assessment",
            fallback_benchmark_id="FALLBACK.BM",
        )
        assert loads(dumps(sched)) == sched
        assert loads(dumps(raw_res)) == raw_res
        assert loads(dumps(fb_res)) == fb_res

    def test_settlement_arithmetic_weighted_and_remaining_dates_without_prices(self):
        from commodex.core.calendar.enums import CalendarStatus
        from commodex.core.calendar.sessions import (
            SessionCalendar,
            SessionOverride,
            SessionSchedule,
            SessionTemplate,
        )
        from commodex.core.calendar.types import CalendarProvenance

        prov = CalendarProvenance(
            "Synthetic exchange session",
            source_version="1",
            published_at=_utc(2026, 12, 1),
            status=CalendarStatus.CONFIRMED,
        )
        tcal = SessionCalendar(
            "TRADING.SYNTH",
            "Europe/London",
            (
                SessionSchedule(
                    (SessionTemplate("day", time(9), time(17)),),
                    provenance=prov,
                ),
            ),
            overrides=(
                SessionOverride(
                    "TRADING.SYNTH", date(2027, 4, 2), closed=True, provenance=prov
                ),
            ),
        )
        # Settlement fixing on an exchange trading calendar
        settle_sched = fs.generate_settlement_fixing_schedule(
            YearMonth(2027, 4),
            calendar=tcal,
            benchmark_id="ICE.BRENT.SETTLE",
            settlement_time=time(19, 30),
            timezone="Europe/London",
            as_of=_utc(2026, 12, 5),
        )
        assert settle_sched.observation_count == 21
        assert date(2027, 4, 2) not in {f.adjusted_date for f in settle_sched.fixings}

        # Arithmetic average over 22 business days in April 2027; 15 historical vs 7 remaining dates without price lookup
        full_cal = BusinessDayCalendar()
        arith = fs.generate_arithmetic_average_schedule(
            YearMonth(2027, 4),
            calendar=full_cal,
            benchmark_id="ASIAN.OPT.M1",
            local_publication_time=time(16, 30),
        )
        cutoff = UTCTimestamp(
            arith.fixings[14].observation_timestamp.value + timedelta(minutes=1)
        )
        hist_dates = fs.get_historical_fixing_dates(arith, as_of=cutoff)
        rem_dates = fs.get_remaining_fixing_dates(arith, as_of=cutoff)
        rem_fixings = fs.get_remaining_unfixed_fixings(arith, as_of=cutoff)
        assert len(hist_dates) == 15
        assert len(rem_dates) == 7
        assert len(rem_fixings) == 7
        assert all(d > hist_dates[-1] for d in rem_dates)

        # Explicit weighted average period helper
        weighted = fs.generate_weighted_average_schedule(
            YearMonth(2027, 4),
            frequency="weekly",
            weekday=4,
            calendar=full_cal,
            benchmark_id="WEEKLY.SWAP",
            weights=[1, 2, 3, 4, 5],
        )
        assert weighted.contractual_total_weight == Decimal(15)
        assert abs(
            weighted.fixings[-1].normalised_weight - Decimal(1) / Decimal(3)
        ) < Decimal("1e-28")
