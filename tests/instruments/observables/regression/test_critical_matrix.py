"""Complete 37-item critical unit test matrix covering every row of Section 52.2."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from commodex.instruments.observables import (
    InMemoryObservationProvider,
    ObservableReference,
    Observation,
    ObservationContext,
    ObservationKey,
    ObservationProvider,
    ObservationRegistry,
    ObservationRequirement,
    ObservationResolver,
    ObservationSnapshot,
    ObservationValue,
    ObservationWindow,
)
from commodex.instruments.observables.adapters import AdapterError
from commodex.instruments.observables.aggregation import (
    AggregationInput,
    aggregate_geometric_mean,
    aggregate_weighted_mean,
)
from commodex.instruments.observables.alignment import (
    AlignableObservation,
    align_nearest,
)
from commodex.instruments.observables.corrections import (
    ContractualRevisionPolicy,
    RevisionConflictError,
    RevisionKind,
    RevisionRecord,
    create_correction,
    get_original_observation,
    get_revision_chain,
    record_revision,
    resolve_revision,
    withdraw_observation,
)
from commodex.instruments.observables.derived import (
    DerivedObservableRegistry,
    register_expression_observable,
)
from commodex.instruments.observables.enums import (
    MissingObservationPolicy,
    ObservationAvailability,
    ObservationStatus,
)
from commodex.instruments.observables.exceptions import (
    InvalidObservationUnitError,
    ObservableReferenceError,
)
from commodex.instruments.observables.flows import (
    compute_reading_delta_with_reset,
    create_cumulative_meter_reading,
    create_gas_flow,
    detect_interval_anomalies,
    power_rate_to_interval_energy,
    record_meter_reset,
)
from commodex.instruments.observables.fx import create_spot_fx
from commodex.instruments.observables.history.temporal import validate_temporal_eligibility
from commodex.instruments.observables.normalisation import normalise_observation, normalise_unit
from commodex.instruments.observables.paths import (
    BarrierDirection,
    BarrierMonitoringOutcome,
    PathPoint,
    PathSamplingDensity,
    create_realised_path,
    evaluate_barrier_monitoring,
)
from commodex.instruments.observables.quality import (
    DetectionStatus,
    create_below_detection_limit_observation,
    is_censored_observation,
    require_quantified_value,
)
from commodex.instruments.observables.requirements import (
    create_requirement,
    get_unresolved_requirements,
)
from commodex.instruments.observables.returns import PricePoint, compute_log_return_series
from commodex.instruments.observables.schedules.types import MonitoringMode
from commodex.instruments.observables.serialisation import from_json, to_json
from commodex.instruments.observables.weather import (
    TemperatureUnit,
    convert_absolute_temperature,
)
from commodex.instruments.specifications.quality.limits import ComplianceStatus, QualityConstraint

T = datetime(2027, 7, 1, 18, 0, tzinfo=UTC)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
REF = ObservableReference(observable_id="PRICE.POWER.DA", observation_type="price")
KEY = ObservationKey(observation_date=T.date())


def _price_obs(val: Decimal, *, obs_id: str = "p1", status: str = "final", avail_at: datetime | None = T, unit: str = "EUR/MWh") -> Observation:
    return Observation(
        observation_id=obs_id,
        observable_reference=REF,
        observation_key=KEY,
        value=ObservationValue(value_type="decimal", value=val, unit=unit, currency="EUR"),
        status=status,
        availability=ObservationAvailability.AVAILABLE,
        published_at=avail_at,
        available_at=avail_at,
    )


def test_52_2_prices_fx_units_and_dimensions() -> None:
    # 1. Valid price observation -> Accepted
    valid = _price_obs(Decimal("65.25"))
    assert valid.value.value == Decimal("65.25")

    # 2. Negative commodity price -> Accepted where applicable (power)
    neg = _price_obs(Decimal("-42.50"), obs_id="p-neg")
    assert neg.value.value == Decimal("-42.50")

    # 3. Negative FX rate -> Rejected
    with pytest.raises((ValueError, TypeError)):
        create_spot_fx("EUR/USD", rate=Decimal("-1.05"), reference_timestamp=T, provider="test")

    # 4. Zero price -> Accepted where applicable
    zero = _price_obs(Decimal("0"), obs_id="p-zero")
    assert zero.value.value == Decimal("0")

    # 5. Invalid observation unit -> Rejected
    with pytest.raises(InvalidObservationUnitError):
        normalise_unit("not_a_real_unit_xyz")

    # 6. Incompatible dimensions -> Explicit conversion requirement or error
    with pytest.raises((InvalidObservationUnitError, ValueError)):
        normalise_observation(valid, target_unit="kg")


def test_52_2_missing_statuses_duplicates_and_temporal_eligibility() -> None:
    req = ObservationRequirement(requirement_id="r1", observable_reference=REF, observation_key=KEY)

    # 7. Missing observation -> Unresolved, not zero
    miss_res = ObservationResolver().resolve(req, observations=[])
    assert not miss_res.is_resolved and miss_res.value is None

    # 8. Preliminary observation -> Correct status retained
    prelim = _price_obs(Decimal("50"), obs_id="p-pre", status="preliminary")
    assert prelim.status is ObservationStatus.PRELIMINARY
    assert not ObservationResolver().resolve(replace(req, required_status="final"), observations=[prelim]).is_resolved

    # 9. Final observation -> Correct eligibility
    fin = _price_obs(Decimal("51"), obs_id="p-fin", status="final")
    assert ObservationResolver().resolve(replace(req, required_status="final"), observations=[fin]).observation == fin

    # 10. Withdrawn observation -> Excluded under applicable policy
    orig_rev = RevisionRecord(
        observation_id="rev-0",
        observable_reference="PRICE.POWER.DA",
        series_key="2027-07-01",
        revision_number=0,
        revision_kind=RevisionKind.ORIGINAL,
        value=Decimal("51"),
        unit="EUR/MWh",
        currency="EUR",
        status=ObservationStatus.FINAL,
        published_at=T,
    )
    wd = withdraw_observation(orig_rev, withdrawal_observation_id="rev-1-wd", withdrawn_at=T + HOUR, reason="Retracted")
    wd_chain = get_revision_chain((orig_rev, wd.withdrawal_entry))
    assert resolve_revision(wd_chain, rule=ContractualRevisionPolicy.LATEST_AVAILABLE).selected_record is None

    # 11. Duplicate record -> Idempotent in revision ingestion; explicit conflict in adapter
    ing1 = record_revision((), orig_rev)
    ing2 = record_revision(ing1.records, orig_rev)
    assert ing2.was_idempotent_duplicate is True

    # 12. Conflicting duplicate -> Structured error
    tampered = replace(orig_rev, value=Decimal("99"))
    with pytest.raises(RevisionConflictError):
        record_revision(ing1.records, tampered)
    with pytest.raises(AdapterError, match="Duplicate"):
        InMemoryObservationProvider([fin, replace(fin, value=replace(fin.value, value=Decimal("99")))])

    # 13. Future publication -> Excluded from historical query
    future_obs = _price_obs(Decimal("70"), obs_id="p-fut", avail_at=T + DAY)
    assert not ObservationResolver().resolve(req, observations=[future_obs], context=ObservationContext(as_of=T)).is_resolved

    # 14. Missing publication timestamp -> Explicit uncertainty handling
    no_pub = Observation(
        observation_id="p-nopub",
        observable_reference=REF,
        observation_key=KEY,
        value=ObservationValue(value_type="decimal", value=Decimal("55"), unit="EUR/MWh"),
        status="final",
    )
    assert validate_temporal_eligibility(no_pub, as_of=T, require_published=True).is_uncertain

    # 15 & 16. Corrected observation -> Original retained; Historical correction query -> Correct vintage
    corr = create_correction(
        orig_rev,
        new_observation_id="rev-1",
        new_value=Decimal("52.50"),
        published_at=T + DAY,
        reason="Official correction",
    ).corrected_record
    chain = get_revision_chain((orig_rev, corr))
    assert get_original_observation(chain.records) == orig_rev
    assert resolve_revision(chain, rule=ContractualRevisionPolicy.LATEST_AVAILABLE, as_of=T).selected_record == orig_rev
    assert resolve_revision(chain, rule=ContractualRevisionPolicy.LATEST_AVAILABLE, as_of=T + DAY).selected_record == corr


def test_52_2_registry_derivation_schedules_aggregation_and_returns() -> None:
    # 17. Unknown observable -> Explicit reference error
    with pytest.raises(ObservableReferenceError):
        ObservationRegistry().get_observable("UNKNOWN.OBS")

    # 18 & 19. Invalid derived dependency & Circular derivation -> Rejected
    dreg = DerivedObservableRegistry()
    register_expression_observable(dreg, derived_id="A", input_dependencies=("B",), expression="B + 1", output_unit="USD/bbl")
    with pytest.raises(ValueError, match="cycle"):
        register_expression_observable(dreg, derived_id="B", input_dependencies=("A",), expression="A + 1", output_unit="USD/bbl")
    with pytest.raises(KeyError):
        dreg.get("NON_EXISTENT_DERIVED")

    # 20. Partial observation schedule -> Correct outstanding requirements
    k1 = ObservationKey(observation_date=date(2027, 7, 1))
    k2 = ObservationKey(observation_date=date(2027, 7, 2))
    partial_req = create_requirement(
        requirement_id="req-sched",
        observable_reference="PRICE.POWER.DA",
        observation_keys=(k1, k2),
    )
    unres = get_unresolved_requirements((partial_req,), observations=(_price_obs(Decimal("50")),), as_of=T)
    assert unres == (partial_req,)

    # 21 & 22. Weighted aggregation denominator & Missing aggregation value policy
    w_res = aggregate_weighted_mean(
        (
            AggregationInput(observation_id="a", value=Decimal("10"), weight=Decimal("1"), unit="USD/bbl"),
            AggregationInput(observation_id="b", value=Decimal("40"), weight=Decimal("3"), unit="USD/bbl"),
        )
    )
    assert w_res.value == Decimal("32.5")
    assert w_res.coverage.included_weight == Decimal("4")

    with pytest.raises(ValueError):
        aggregate_weighted_mean(
            (
                AggregationInput(observation_id="a", value=Decimal("10"), weight=Decimal("1"), unit="USD/bbl"),
                AggregationInput(observation_id="b", value=None, weight=Decimal("1"), unit="USD/bbl"),
            ),
            missing_policy=MissingObservationPolicy.ERROR,
        )

    # 23. Invalid geometric average -> Domain error
    with pytest.raises(ValueError):
        aggregate_geometric_mean(
            (
                AggregationInput(observation_id="a", value=Decimal("10"), unit="USD/bbl"),
                AggregationInput(observation_id="b", value=Decimal("-5"), unit="USD/bbl"),
            )
        )

    # 24. Log return on non-positive price -> Domain error
    with pytest.raises(ValueError):
        compute_log_return_series(
            "POWER",
            (
                PricePoint(reference_date=date(2027, 7, 1), value=Decimal("10"), unit="EUR/MWh", currency="EUR"),
                PricePoint(reference_date=date(2027, 7, 2), value=Decimal("0"), unit="EUR/MWh", currency="EUR"),
            ),
        )


def test_52_2_flows_dst_weather_quality_paths_alignment_providers_and_snapshots() -> None:
    # 25. Cumulative meter reset -> Correct configured reset treatment
    r_prev = create_cumulative_meter_reading("M1", reading_at=T, reading_value=Decimal("980"), unit="MWh")
    r_curr = create_cumulative_meter_reading("M1", reading_at=T + HOUR, reading_value=Decimal("20"), unit="MWh")
    reset_ev = record_meter_reset(
        "M1",
        reset_at=T + timedelta(minutes=30),
        pre_reset_reading=Decimal("1000"),
        post_reset_reading=Decimal("0"),
        unit="MWh",
        is_counter_rollover=True,
        rollover_limit=Decimal("1000"),
    )
    assert compute_reading_delta_with_reset(r_prev, r_curr, reset_event=reset_ev) == Decimal("40")

    # 26 & 27. DST-shortened (23h) and DST-extended (25h) delivery days
    spring = datetime(2027, 3, 28, 0, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    autumn = datetime(2027, 10, 31, 0, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    assert power_rate_to_interval_energy("P", average_power_mw=Decimal("10"), start=spring, end=spring + DAY).value == Decimal("230")
    assert power_rate_to_interval_energy("P", average_power_mw=Decimal("10"), start=autumn, end=autumn + DAY).value == Decimal("250")

    # 28. Overlapping flow intervals -> Explicit overlap treatment
    f1 = create_gas_flow("f1", value=Decimal("100"), unit="MWh", interval=ObservationWindow(start=T, end=T + 2 * HOUR))
    f2 = create_gas_flow("f2", value=Decimal("50"), unit="MWh", interval=ObservationWindow(start=T + HOUR, end=T + 3 * HOUR))
    anomalies = detect_interval_anomalies((f1, f2))
    assert anomalies.overlapping_pairs

    # 29. Temperature conversion -> Correct temperature basis (affine Celsius <-> Fahrenheit)
    assert convert_absolute_temperature(Decimal("0"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("32")
    assert convert_absolute_temperature(Decimal("100"), TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT) == Decimal("212")

    # 30. Missing assay -> Insufficient information
    rule = QualityConstraint("max_sulphur", ("sulphur",))
    assert rule.evaluate({}, {"max_sulphur": lambda x: x["sulphur"] <= Decimal("0.5")}) == ComplianceStatus.INSUFFICIENT_INFORMATION

    # 31. Below-detection-limit assay -> Censored measurement preserved (NEVER coerced to zero)
    dl = create_below_detection_limit_observation(
        "mercury",
        detection_limit=Decimal("0.01"),
        measurement_unit="ppm",
    )
    assert dl.detection_status is DetectionStatus.BELOW_DETECTION_LIMIT
    assert dl.measured_value is None
    assert is_censored_observation(dl) is True
    with pytest.raises(ValueError):
        require_quantified_value(dl)

    # 32. Sparse barrier observations -> No false continuous-monitoring conclusion
    sparse = create_realised_path(
        "P-SPARSE",
        observable_reference="PRICE.CRUDE",
        points=(
            PathPoint(observation_id="a", timestamp=T, value=Decimal("70"), unit="USD/bbl"),
            PathPoint(observation_id="b", timestamp=T + DAY, value=Decimal("75"), unit="USD/bbl"),
        ),
        unit="USD/bbl",
        sampling_density=PathSamplingDensity.SPARSE_OR_DISCRETE,
    )
    b_res = evaluate_barrier_monitoring(
        sparse,
        barrier_level=Decimal("80"),
        direction=BarrierDirection.UP,
        required_monitoring_mode=MonitoringMode.CONTINUOUS,
    )
    assert b_res.outcome is BarrierMonitoringOutcome.NOT_TRIGGERED_AT_OBSERVED_POINTS

    # 33. Historical nearest alignment -> No future leakage
    early = AlignableObservation(observation_id="e", observable_reference="X", value=Decimal("10"), unit="USD/bbl", observed_at=T, available_at=T)
    later = AlignableObservation(observation_id="l", observable_reference="X", value=Decimal("20"), unit="USD/bbl", observed_at=T + timedelta(minutes=10), available_at=T + timedelta(minutes=10))
    near_res = align_nearest((T + timedelta(minutes=9),), (early, later), as_of=T + timedelta(minutes=9))
    assert near_res.matches[0].matched_observation == early

    # 34. Provider fallback -> Explicit trace
    alt_ref = ObservableReference(observable_id="PRICE.POWER.BACKUP", observation_type="price")
    alt_obs = replace(_price_obs(Decimal("61"), obs_id="p-alt"), observable_reference=alt_ref)
    reg = ObservationRegistry()
    reg.register_provider(InMemoryObservationProvider([alt_obs], provider_id="backup_feed"))
    fb_req = ObservationRequirement(
        requirement_id="r-fb",
        observable_reference=REF,
        observation_key=KEY,
        alternative_references=(alt_ref,),
        missing_data_policy=MissingObservationPolicy.SUBSTITUTE,
    )
    fb_res = ObservationResolver(reg).resolve(fb_req)
    assert fb_res.value.value == Decimal("61")
    assert fb_res.applied_fallbacks == ("substitute:PRICE.POWER.BACKUP",)

    # 35. External custom provider -> Accepted through protocol
    custom_obs = _price_obs(Decimal("62.50"), obs_id="p-custom")

    class _CustomProvider:
        provider_id = "custom.socket"

        def get_observation(self, requirement, *, context):
            return custom_obs

    cp = _CustomProvider()
    assert isinstance(cp, ObservationProvider)
    reg2 = ObservationRegistry()
    reg2.register_provider(cp)
    assert ObservationResolver(reg2).resolve(ObservationRequirement(requirement_id="r-c", observable_reference=REF, observation_key=KEY)).provider_reference == "custom.socket"

    # 36. JSON round-trip -> Equivalent observation
    assert from_json(to_json(custom_obs)) == custom_obs

    # 37. Snapshot restoration -> Identical selected revisions
    v1 = _price_obs(Decimal("60"), obs_id="v1", avail_at=T)
    v2 = replace(v1, observation_id="v2", value=replace(v1.value, value=Decimal("64")), available_at=T + DAY, published_at=T + DAY, supersedes_id=v1.observation_id)
    res_t = ObservationResolver().resolve(
        ObservationRequirement(requirement_id="r-snap", observable_reference=REF, observation_key=KEY),
        observations=[v1, v2],
        context=ObservationContext(as_of=T),
    )
    snap = ObservationSnapshot.from_resolutions([res_t], knowledge_time=T)
    restored_snap = from_json(to_json(snap))
    assert ObservationResolver(snapshot=restored_snap).resolve(
        ObservationRequirement(requirement_id="r-snap", observable_reference=REF, observation_key=KEY)
    ).observation == v1
