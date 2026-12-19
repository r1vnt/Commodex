"""Tests for observables temporal infrastructure and point-in-time resolution (Sections 6.1-6.3)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import (
    ObservationAvailability,
    ObservationOrigin,
    ObservationStatus,
    ObservationValueType,
    RevisionPolicy,
)
from commodex.instruments.observables.history import (
    KnowledgeTimeSource,
    MissingTimestampPolicy,
    PointInTimeResolutionResult,
    TemporalEligibilityStatus,
    TimeDimension,
    extract_timestamps,
    filter_by_knowledge_time,
    filter_by_observation_time,
    filter_by_publication_time,
    get_final_observation,
    get_first_published_observation,
    get_latest_available_observation,
    get_observation_as_of,
    get_observation_history,
    get_observation_revision,
    validate_temporal_eligibility,
)
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationValue,
    ObservationWindow,
)


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def test_section_6_1_all_eleven_time_dimensions_and_naive_rejection() -> None:
    assert {d.value for d in TimeDimension} == {
        "reference_date",
        "observation_interval",
        "observed_at",
        "calculated_at",
        "published_at",
        "available_at",
        "received_at",
        "recorded_at",
        "revised_at",
        "effective_from",
        "effective_to",
    }

    win = ObservationWindow(start=date(2027, 1, 4), end=date(2027, 1, 5))
    obs = Observation(
        observation_id="OBS.FULL.1",
        observable_reference=ObservableReference(observable_id="BENCHMARK.CRUDE.EXAMPLE"),
        observation_key=ObservationKey(window=win),
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("75.20"), currency="USD"),
        status=ObservationStatus.CORRECTED,
        availability=ObservationAvailability.AVAILABLE,
        origin=ObservationOrigin.ASSESSED,
        observed_at=_utc(2027, 1, 4, 16, 30),
        calculated_at=_utc(2027, 1, 4, 17, 0),
        published_at=_utc(2027, 1, 5, 8, 0),
        available_at=_utc(2027, 1, 5, 8, 5),
        received_at=_utc(2027, 1, 5, 8, 6),
        recorded_at=_utc(2027, 1, 5, 8, 7),
        revised_at=_utc(2027, 1, 6, 9, 0),
        effective_from=date(2027, 1, 4),
        effective_to=date(2027, 12, 31),
    )
    ts = extract_timestamps(obs)
    assert ts.observation_interval == win
    assert ts.observed_at == _utc(2027, 1, 4, 16, 30)
    assert ts.calculated_at == _utc(2027, 1, 4, 17, 0)
    assert ts.published_at == _utc(2027, 1, 5, 8, 0)
    assert ts.available_at == _utc(2027, 1, 5, 8, 5)
    assert ts.received_at == _utc(2027, 1, 5, 8, 6)
    assert ts.recorded_at == _utc(2027, 1, 5, 8, 7)
    assert ts.revised_at == _utc(2027, 1, 6, 9, 0)
    assert ts.effective_from == date(2027, 1, 4)
    assert ts.effective_to == date(2027, 12, 31)

    # Naive timestamps and inverted effective bounds are strictly rejected
    with pytest.raises(Exception):
        Observation(
            observation_id="OBS.NAIVE",
            observable_reference=ObservableReference(observable_id="BENCHMARK.CRUDE.EXAMPLE"),
            observation_key=ObservationKey(observation_date=date(2027, 1, 4)),
            value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("75.20")),
            received_at=datetime(2027, 1, 5, 8, 0),  # Naive!
        )
    with pytest.raises(ValueError, match="effective_from cannot exceed effective_to"):
        Observation(
            observation_id="OBS.BAD.EFF",
            observable_reference=ObservableReference(observable_id="BENCHMARK.CRUDE.EXAMPLE"),
            observation_key=ObservationKey(observation_date=date(2027, 1, 4)),
            value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("75.20")),
            effective_from=date(2027, 6, 1),
            effective_to=date(2027, 1, 1),
        )


def test_section_6_2_and_6_3_alfred_point_in_time_resolution_and_revision_history() -> None:
    """Section 6.2 benchmark example: assessed 4 Jan, published 5 Jan ($75.20), corrected 6 Jan ($75.35)."""
    ref = ObservableReference(observable_id="BENCHMARK.EXAMPLE.CRUDE")
    key = ObservationKey(observation_date=date(2027, 1, 4))

    obs_prelim = Observation(
        observation_id="OBS.JAN4.V1",
        observable_reference=ref,
        observation_key=key,
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("75.20"), currency="USD"),
        status=ObservationStatus.PRELIMINARY,
        origin=ObservationOrigin.ASSESSED,
        observed_at=_utc(2027, 1, 4, 16, 30),
        published_at=_utc(2027, 1, 5, 10, 0),
        available_at=_utc(2027, 1, 5, 10, 0),
        recorded_at=_utc(2027, 1, 5, 10, 1),
        revision_id="REV1",
    )
    obs_corrected = Observation(
        observation_id="OBS.JAN4.V2",
        observable_reference=ref,
        observation_key=key,
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("75.35"), currency="USD"),
        status=ObservationStatus.CORRECTED,
        origin=ObservationOrigin.ASSESSED,
        observed_at=_utc(2027, 1, 4, 16, 30),
        published_at=_utc(2027, 1, 6, 11, 0),
        available_at=_utc(2027, 1, 6, 11, 0),
        recorded_at=_utc(2027, 1, 6, 11, 2),
        revised_at=_utc(2027, 1, 6, 11, 0),
        revision_id="REV2",
        supersedes_id="OBS.JAN4.V1",
    )
    pool = (obs_corrected, obs_prelim)  # Intentionally unsorted input

    # Knowledge date 4 Jan -> not yet published!
    assert get_observation_as_of(pool, as_of=date(2027, 1, 4), key=key) is None

    # Exact sub-day timestamp cutoff: ineligible at 09:59Z, eligible at 10:00Z on 5 Jan
    assert get_observation_as_of(pool, as_of=_utc(2027, 1, 5, 9, 59), key=key) is None
    as_of_jan5 = get_observation_as_of(pool, as_of=_utc(2027, 1, 5, 10, 0), key=key)
    assert as_of_jan5 is obs_prelim
    assert as_of_jan5.value.value == Decimal("75.20")

    # Knowledge date 5 Jan -> first published ($75.20); 6 Jan correction strictly excluded!
    assert get_observation_as_of(pool, as_of=date(2027, 1, 5), key=key) is obs_prelim

    # Knowledge date 6 Jan -> $75.35 under LATEST_AVAILABLE, $75.20 under FIRST_PUBLISHED
    assert get_observation_as_of(pool, as_of=date(2027, 1, 6), key=key) is obs_corrected
    assert (
        get_observation_as_of(pool, as_of=date(2027, 1, 6), key=key, revision_policy=RevisionPolicy.FIRST_PUBLISHED)
        is obs_prelim
    )

    # First published, latest available, final, revision lookup, and full preserved history
    assert get_first_published_observation(pool, as_of=date(2027, 1, 6), key=key) is obs_prelim
    assert get_latest_available_observation(pool, as_of=date(2027, 1, 5), key=key) is obs_prelim
    assert get_latest_available_observation(pool, as_of=date(2027, 1, 6), key=key) is obs_corrected
    assert get_final_observation(pool, as_of=date(2027, 1, 5), key=key) is None  # Preliminary only on Jan 5
    assert get_final_observation(pool, as_of=date(2027, 1, 6), key=key) is obs_corrected

    assert get_observation_revision(pool, revision_id="REV2", as_of=date(2027, 1, 5)) is None
    assert get_observation_revision(pool, revision_id="REV2", as_of=date(2027, 1, 6)) is obs_corrected

    hist = get_observation_history(pool, key=key)
    assert hist == (obs_prelim, obs_corrected)  # Lineage-preserved chronological order


def test_section_6_3_no_timestamp_fabrication_and_filters() -> None:
    ref = ObservableReference(observable_id="BENCHMARK.EXAMPLE.GAS")
    key = ObservationKey(observation_date=date(2027, 1, 4))

    # Observation with NO publication/availability/received/recorded timestamp!
    obs_no_ts = Observation(
        observation_id="OBS.UNKNOWN.PUB",
        observable_reference=ref,
        observation_key=key,
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("32.50"), currency="EUR"),
        status=ObservationStatus.FINAL,
    )

    # Strict eligibility MUST report UNCERTAIN and MUST NOT fabricate published_at from observation_date
    elig = validate_temporal_eligibility(obs_no_ts, as_of=date(2027, 1, 10))
    assert elig.status is TemporalEligibilityStatus.UNCERTAIN
    assert elig.knowledge_timestamp is None
    assert TimeDimension.PUBLISHED_AT in elig.missing_timestamps

    # MissingTimestampPolicy.EXCLUDE excludes the observation
    assert (
        get_observation_as_of((obs_no_ts,), as_of=date(2027, 1, 10), missing_timestamp_policy=MissingTimestampPolicy.EXCLUDE)
        is None
    )

    # MissingTimestampPolicy.UNCERTAIN returns an explicit PointInTimeResolutionResult(status=UNCERTAIN)
    uncertain_res = get_observation_as_of(
        (obs_no_ts,),
        as_of=date(2027, 1, 10),
        missing_timestamp_policy=MissingTimestampPolicy.UNCERTAIN,
    )
    assert isinstance(uncertain_res, PointInTimeResolutionResult)
    assert uncertain_res.is_uncertain is True
    assert uncertain_res.uncertain_observations == (obs_no_ts,)

    # MissingTimestampPolicy.ERROR raises ValueError
    with pytest.raises(ValueError, match="never fabricated"):
        get_observation_as_of((obs_no_ts,), as_of=date(2027, 1, 10), missing_timestamp_policy=MissingTimestampPolicy.ERROR)

    # Filtering by observation_time, publication_time, and knowledge_time
    obs_dated = Observation(
        observation_id="OBS.DATED.1",
        observable_reference=ref,
        observation_key=ObservationKey(observation_date=date(2027, 1, 4)),
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("31.00"), currency="EUR"),
        status=ObservationStatus.FINAL,
        observed_at=_utc(2027, 1, 4, 17, 0),
        published_at=_utc(2027, 1, 5, 9, 0),
        available_at=_utc(2027, 1, 5, 9, 30),
    )
    obs_later = Observation(
        observation_id="OBS.DATED.2",
        observable_reference=ref,
        observation_key=ObservationKey(observation_date=date(2027, 1, 5)),
        value=ObservationValue(value_type=ObservationValueType.DECIMAL, value=Decimal("33.00"), currency="EUR"),
        status=ObservationStatus.FINAL,
        observed_at=_utc(2027, 1, 5, 17, 0),
        published_at=_utc(2027, 1, 6, 9, 0),
        available_at=_utc(2027, 1, 6, 9, 30),
    )
    all_three = (obs_no_ts, obs_dated, obs_later)

    # Filter by observation_time (exact datetime excludes obs_no_ts without fabricating observed_at)
    assert filter_by_observation_time(all_three, start=_utc(2027, 1, 4, 0, 0), end=_utc(2027, 1, 4, 23, 59)) == (obs_dated,)
    # Filter by publication_time strictly uses published_at
    assert filter_by_publication_time(all_three, start=_utc(2027, 1, 5, 0, 0), end=_utc(2027, 1, 5, 23, 59)) == (obs_dated,)
    # Filter by knowledge_time under AVAILABLE_AT distinguishes 09:15Z vs 09:30Z
    assert filter_by_knowledge_time(all_three, as_of=_utc(2027, 1, 5, 9, 15), knowledge_source=KnowledgeTimeSource.AVAILABLE_AT) == ()
    assert filter_by_knowledge_time(all_three, as_of=_utc(2027, 1, 5, 9, 30), knowledge_source=KnowledgeTimeSource.AVAILABLE_AT) == (obs_dated,)
    assert filter_by_knowledge_time(all_three, as_of=_utc(2027, 1, 5, 9, 15), knowledge_source=KnowledgeTimeSource.PUBLISHED_AT) == (obs_dated,)
