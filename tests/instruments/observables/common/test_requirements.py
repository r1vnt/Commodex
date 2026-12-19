"""Unit tests for Section 42 — Observable requirements (observables/requirements.py)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from commodex.instruments.observables.enums import (
    MissingObservationPolicy,
    ObservationAvailability,
    ObservationStatus,
    ObservationValueType,
    RevisionPolicy,
)
from commodex.instruments.observables.requirements import (
    ObservationRequirement,
    RequirementCategory,
    RequirementResolutionStatus,
    create_requirement,
    get_required_dependencies,
    get_required_observables,
    get_required_observation_keys,
    get_requirement_coverage,
    get_unresolved_requirements,
    merge_compatible_requirements,
    resolve_requirement,
    resolve_requirements,
    validate_requirement,
)
from commodex.instruments.observables.types import (
    ObservableReference,
    Observation,
    ObservationKey,
    ObservationSchedule,
    ObservationValue,
    ObservationWindow,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def _make_obs(
    *,
    obs_id: str,
    observable_id: str,
    key: ObservationKey,
    val: Decimal,
    unit: str = "USD/bbl",
    currency: str | None = "USD",
    status: ObservationStatus = ObservationStatus.FINAL,
    available_at: datetime | None = None,
) -> Observation:
    avail = available_at or _utc(2026, 1, 31, 18)
    return Observation(
        observation_id=obs_id,
        observable_reference=ObservableReference(observable_id=observable_id),
        observation_key=key,
        value=ObservationValue(
            value_type=ObservationValueType.DECIMAL,
            value=val,
            unit=unit,
            currency=currency,
        ),
        status=status,
        availability=ObservationAvailability.AVAILABLE,
        published_at=avail,
        available_at=avail,
    )


def test_section_42_1_january_swap_exposes_22_fixing_requirements_without_values() -> None:
    # Generate 22 January 2026 weekdays (Jan 1..30 excluding weekends -> 22 business days)
    jan_keys = tuple(
        ObservationKey(observation_date=date(2026, 1, d))
        for d in range(1, 32)
        if date(2026, 1, d).weekday() < 5
    )
    assert len(jan_keys) == 22

    schedule = ObservationSchedule(keys=jan_keys, schedule_id="SCHED.JAN26.CRUDE.FIXINGS")
    swap_req = create_requirement(
        requirement_id="REQ.SWAP.JAN26.AVG",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        observation_keys=schedule,
        required_unit="USD/bbl",
        required_currency="USD",
        required_status=ObservationStatus.FINAL,
        revision_policy=RevisionPolicy.FINAL_ONLY,
        missing_data_policy=MissingObservationPolicy.ERROR,
        instrument_reference="SWAP.CRUDE.JAN26",
    )

    assert swap_req.category is RequirementCategory.SCHEDULED_OBSERVATIONS
    assert swap_req.observation_schedule_reference == "SCHED.JAN26.CRUDE.FIXINGS"
    assert validate_requirement(swap_req).is_valid

    # Instrument exposes all required observables and all 22 fixing keys BEFORE any values exist!
    req_obs = get_required_observables((swap_req,))
    assert [str(r.observable_id) for r in req_obs] == ["BENCHMARK.CRUDE.DAILY"]
    req_keys = get_required_observation_keys((swap_req,))
    assert len(req_keys) == 22

    # Coverage with 0 supplied observations -> unresolved, 0/22 keys
    cov0 = get_requirement_coverage((swap_req,), observations=())
    assert cov0.total_required_keys == 22
    assert cov0.resolved_keys_count == 0
    assert cov0.missing_keys_count == 22
    assert cov0.is_complete is False
    assert get_unresolved_requirements((swap_req,), observations=()) == (swap_req,)

    # Supply first 11 fixing prices -> partially resolved (50% key coverage)
    half_obs = tuple(
        _make_obs(
            obs_id=f"obs-{i}",
            observable_id="BENCHMARK.CRUDE.DAILY",
            key=k,
            val=Decimal("75.00") + Decimal(i),
            available_at=_utc(2026, 1, k.observation_date.day, 18),  # type: ignore[union-attr]
        )
        for i, k in enumerate(jan_keys[:11])
    )
    res_half = resolve_requirement(swap_req, half_obs, as_of=_utc(2026, 1, 20, 20))
    assert res_half.status is RequirementResolutionStatus.PARTIALLY_RESOLVED
    assert len(res_half.resolved_observations) == 11
    assert len(res_half.missing_keys) == 11
    cov_half = get_requirement_coverage((res_half,))
    assert cov_half.key_coverage_ratio == Decimal("0.5")


def test_section_42_2_and_42_3_all_nine_categories_resolution_dependencies_and_merging() -> None:
    assert {c.value for c in RequirementCategory} == {
        "single_observation",
        "scheduled_observations",
        "interval_observations",
        "path_observations",
        "event_observation",
        "conditional_observation",
        "alternative_observation",
        "derived_observation",
        "composite_observation",
    }

    k_term = ObservationKey(observation_date=date(2026, 7, 31))
    k_int = ObservationKey(
        window=ObservationWindow(start=_utc(2026, 7, 1, 10), end=_utc(2026, 7, 1, 10) + timedelta(minutes=30))
    )

    # Exact Section 42.1 dataclass instantiation
    r_single = ObservationRequirement(
        requirement_id="req-single",
        observable_reference=ObservableReference(observable_id="PRICE.FUTURE.SETTLE"),
        observation_key=k_term,
        observation_schedule_reference=None,
        required_unit="USD/bbl",
        required_currency="USD",
        required_status=ObservationStatus.FINAL,
        revision_policy=RevisionPolicy.LATEST_AVAILABLE,
        missing_data_policy=MissingObservationPolicy.ERROR,
        required=True,
    )
    r_interval = create_requirement(
        requirement_id="req-interval",
        observable_reference="FLOW.POWER.GEN.HH",
        observation_key=k_int,
        required_unit="MWh",
    )
    r_path = create_requirement(
        requirement_id="req-path",
        observable_reference="PRICE.SPOT.CRUDE.CONT",
        observation_schedule_reference="SCHED.BARRIER.JUL26",
        category=RequirementCategory.PATH_OBSERVATIONS,
    )
    r_event = create_requirement(
        requirement_id="req-event",
        observable_reference="EVENT.DELIVERY.CONFIRM",
        category=RequirementCategory.EVENT_OBSERVATION,
    )
    r_cond = create_requirement(
        requirement_id="req-cond",
        observable_reference="QUALITY.ASSAY.SULPHUR",
        observation_key=k_term,
        condition_reference="COND.SHIPMENT_OCCURRED",
    )
    r_alt = create_requirement(
        requirement_id="req-alt",
        observable_reference="BENCHMARK.PRIMARY.GAS",
        observation_key=k_term,
        required_unit="USD/MMBtu",
        required_currency="USD",
        alternative_references=("BENCHMARK.FALLBACK.GAS",),
    )
    r_derived = create_requirement(
        requirement_id="req-derived",
        observable_reference="SPREAD.CLEAN_SPARK",
        observation_key=k_term,
        dependency_references=("PRICE.POWER.DA", "PRICE.GAS.DA", "PRICE.CARBON.EUA"),
    )
    r_comp = create_requirement(
        requirement_id="req-comp",
        observable_reference="BASKET.ENERGY.Q3",
        sub_requirements=(r_single, r_alt),
    )

    for r in (r_single, r_interval, r_path, r_event, r_cond, r_alt, r_derived, r_comp):
        assert validate_requirement(r).is_valid

    # Invalid conditional without condition_reference is caught
    bad_cond = ObservationRequirement(
        requirement_id="req-bad-cond",
        observable_reference=ObservableReference(observable_id="QUALITY.ASSAY"),
        category=RequirementCategory.CONDITIONAL_OBSERVATION,
    )
    assert not validate_requirement(bad_cond).is_valid

    # Dependencies extraction exposes derived inputs, alternatives, and composite children
    deps = get_required_dependencies((r_derived, r_alt, r_comp))
    kinds = {(d.requirement_id, str(d.target_observable_id), d.dependency_kind) for d in deps}
    assert ("req-derived", "PRICE.CARBON.EUA", "derived_input") in kinds
    assert ("req-alt", "BENCHMARK.FALLBACK.GAS", "alternative_fallback") in kinds
    assert ("req-comp", "PRICE.FUTURE.SETTLE", "composite_child") in kinds

    # Alternative fallback resolution & conditional NOT_APPLICABLE
    obs_pool = (
        _make_obs(
            obs_id="obs-settle",
            observable_id="PRICE.FUTURE.SETTLE",
            key=k_term,
            val=Decimal("78.50"),
            unit="USD/bbl",
            currency="USD",
            available_at=_utc(2026, 7, 31, 18),
        ),
        _make_obs(
            obs_id="obs-gas-fb",
            observable_id="BENCHMARK.FALLBACK.GAS",
            key=k_term,
            val=Decimal("3.45"),
            unit="USD/MMBtu",
            currency="USD",
            available_at=_utc(2026, 7, 31, 18),
        ),
    )
    batch = resolve_requirements(
        (r_single, r_alt, r_cond, r_comp),
        obs_pool,
        as_of=_utc(2026, 7, 31, 20),
        condition_states={"COND.SHIPMENT_OCCURRED": False},
    )
    by_id = {res.requirement.requirement_id: res for res in batch.results}
    assert by_id["req-single"].status is RequirementResolutionStatus.RESOLVED
    assert by_id["req-alt"].status is RequirementResolutionStatus.RESOLVED_VIA_ALTERNATIVE
    assert by_id["req-alt"].key_outcomes[0].used_alternative_observable == "BENCHMARK.FALLBACK.GAS"
    assert by_id["req-cond"].status is RequirementResolutionStatus.NOT_APPLICABLE
    assert by_id["req-comp"].status is RequirementResolutionStatus.RESOLVED
    assert get_requirement_coverage(batch).is_complete is True
    assert get_unresolved_requirements(batch) == ()

    # Merging compatible requirements unions keys; incompatible policies are NEVER silently merged
    k1 = ObservationKey(observation_date=date(2026, 8, 1))
    k2 = ObservationKey(observation_date=date(2026, 8, 2))
    m1 = create_requirement(
        requirement_id="m1",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        observation_key=k1,
        required_unit="USD/bbl",
        required_currency="USD",
        revision_policy=RevisionPolicy.FINAL_ONLY,
    )
    m2 = create_requirement(
        requirement_id="m2",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        observation_key=k2,
        required_unit="USD/bbl",
        required_currency="USD",
        revision_policy=RevisionPolicy.FINAL_ONLY,
    )
    m_incompat = create_requirement(
        requirement_id="m3",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        observation_key=k2,
        required_unit="USD/bbl",
        required_currency="USD",
        revision_policy=RevisionPolicy.FIRST_PUBLISHED,
    )
    merged = merge_compatible_requirements((m1, m2, m_incompat))
    assert len(merged) == 2
    assert len(merged[0].effective_keys) == 2
    assert merged[0].metadata["merged_from_requirement_ids"] == ("m1", "m2")
    assert merged[1].requirement_id == "m3"
