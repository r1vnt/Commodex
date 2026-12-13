from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from commodex.core.calendar.periods.fixings import (
    FixingSchedule, PriceReference, PricingObservation, ScheduledFixing,
    get_period_observation_schedule_as_of,
)
from commodex.core.conventions import EffectivePeriod
from commodex.core.conventions.day_count import (
    AssessmentPublication, AssessmentStatus, BenchmarkSubstitution, ScheduledAssessment,
    assessment_exposure, assessment_from_fixings, count_assessment_days,
)

D = date(2026, 1, 5)
NEXT = D + timedelta(days=1)
LATER = NEXT + timedelta(days=1)


def test_independent_dates():
    scheduled = ScheduledAssessment("A", D, fixing_date=LATER)
    release = AssessmentPublication("A", NEXT, LATER, scheduled_date=D)
    result = assessment_exposure([scheduled], [release], as_of=LATER)
    assert result.scheduled_assessment_dates == (D,)
    assert result.actual_assessment_dates == (NEXT,)
    assert result.publication_dates == (LATER,)
    assert result.fixing_dates == (LATER,)
    assert count_assessment_days(result) == 1


def test_confirmed_assessment_before_publication():
    slot = ScheduledAssessment("A", D, expected_publication_date=LATER, actual_assessment_date=NEXT)
    result = assessment_exposure([slot], as_of=NEXT)
    assert result.actual_assessment_dates == (NEXT,)
    assert result.publication_dates == ()
    assert result.entries[0].status == AssessmentStatus.PENDING
    assert count_assessment_days(result) == 0
    with pytest.raises(ValueError, match="cutoff"):
        assessment_exposure([slot], as_of=D)


def test_preliminary_final_and_correction_as_of():
    schedule = [ScheduledAssessment("A", D)]
    early = AssessmentPublication("A", D, D, is_preliminary=True)
    final = AssessmentPublication("A", D, NEXT)
    correction = AssessmentPublication("A", D, LATER, is_corrected=True, revision=1)
    releases = [correction, early, final]
    before = assessment_exposure(schedule, releases, as_of=D)
    assert before.entries[0].status == AssessmentStatus.PRELIMINARY
    assert not before.missing_assessments
    assert count_assessment_days(before) == 0
    assert count_assessment_days(assessment_exposure(
        schedule, releases, as_of=D, allow_preliminary=True
    )) == 1
    assert assessment_exposure(schedule, releases, as_of=NEXT).publication_dates == (NEXT,)
    corrected = assessment_exposure(schedule, releases, as_of=LATER)
    assert corrected.entries[0].status == AssessmentStatus.CORRECTED
    assert corrected.publication_dates == (LATER,)
    assert len(corrected.eligible_assessments) == 1
    original = assessment_exposure(schedule, releases, as_of=LATER, accept_corrections=False)
    assert original.entries[0].publication == final


def test_due_pending_future_and_exclusions():
    result = assessment_exposure([
        ScheduledAssessment("A", D),
        ScheduledAssessment("A", NEXT, expected_publication_date=LATER),
        ScheduledAssessment("A", LATER),
        ScheduledAssessment("B", D, excluded=True),
    ], as_of=NEXT)
    assert [e.status for e in result.entries] == [
        AssessmentStatus.MISSING, AssessmentStatus.PENDING,
        AssessmentStatus.SCHEDULED, AssessmentStatus.EXCLUDED,
    ]
    assert len(result.missing_assessments) == len(result.excluded_assessments) == 1


def test_multi_benchmark_and_substitution_boundaries():
    slots = [ScheduledAssessment(b, d) for b in ("A", "B") for d in (D, NEXT)]
    pubs = [AssessmentPublication(b, d, NEXT) for b in ("A", "B", "C") for d in (D, NEXT)]
    rule = BenchmarkSubstitution("A", "C", EffectivePeriod(D, NEXT))
    result = assessment_exposure(slots, pubs, as_of=NEXT, substitutions=[rule])
    assert [e.effective_benchmark_id for e in result.entries] == ["C", "A", "B", "B"]
    assert result.entries[0].substituted
    assert len(result.eligible_assessments) == 4
    assert count_assessment_days(result) == count_assessment_days(result, benchmark_id="A") == 2
    assert result.publication_dates == (NEXT,)
    with pytest.raises(ValueError, match="Overlapping"):
        assessment_exposure(slots, pubs, as_of=NEXT, substitutions=[rule, rule])
    with pytest.raises(ValueError, match="Duplicate"):
        assessment_exposure(slots * 2, as_of=D)


def test_calendar_cutoff_and_local_publication_date():
    instant = datetime(2026, 1, 6, 1, tzinfo=UTC)
    published = instant + timedelta(hours=6)
    ref = PriceReference("vendor", "A", timezone="America/New_York")
    fixing = ScheduledFixing("id", "A", instant, published, scheduled_date=D, adjusted_date=NEXT)
    schedule = FixingSchedule("schedule", "period", "A", (fixing,), instant, price_reference=ref)
    observation = PricingObservation("obs", "id", "A", 5, instant, published, published,
                                     published, "vendor", reference_date=D)
    before = get_period_observation_schedule_as_of(schedule, [observation], None, instant)
    after = get_period_observation_schedule_as_of(schedule, [observation], None, published)
    assert assessment_from_fixings(before).entries[0].status == AssessmentStatus.PENDING
    result = assessment_from_fixings(after)
    assert result.actual_assessment_dates == (D,)
    assert result.fixing_dates == result.publication_dates == (NEXT,)
    assert count_assessment_days(result) == 1
    with pytest.raises(ValueError, match="cutoffs"):
        assessment_from_fixings(before, after)
    excluded = replace(after, excluded_ids=("id",))
    assert count_assessment_days(assessment_from_fixings(excluded)) == 0
