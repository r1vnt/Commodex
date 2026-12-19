"""Unit tests for Section 35 — Observation state (observables/state/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.enums import (
    ObservationAvailability,
    ObservationOrigin,
    ObservationStatus,
)
from commodex.instruments.observables.types import ObservationKey
from commodex.instruments.observables.fixings import (
    FixingClassification,
    FixingRecord,
    FixingRequirement,
    FixingSeries,
    RejectedCandidate,
    ResolvedFixingEntry,
    FixingRejectionReason,
)
from commodex.instruments.observables.paths import (
    PathPoint,
    PathSamplingDensity,
    create_projected_path,
    create_realised_path,
)
from commodex.instruments.observables.state import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    ObservationStateTransitionError,
    ObservationStateVector,
    ProvenanceState,
    RevisionState,
    StateRequirementItem,
    StateScope,
    StateTransitionKind,
    apply_state_transition,
    availability_from_observation,
    build_fixing_state,
    build_observation_state,
    build_path_state,
    create_original_revision_state,
    create_state_snapshot,
    diff_state_snapshots,
    evaluate_completeness,
    extract_pending_state,
    extract_realised_state,
    finality_from_observation_status,
    provenance_from_observation_origin,
    record_observation_revision,
    transition_observation_state,
    validate_fixing_state,
    validate_observation_state,
    validate_path_state,
    validate_revision_state,
    validate_state_snapshot,
    validate_state_transition,
    validate_state_vector,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_thirteen_state_modules_importable() -> None:
    modules = (
        "__init__",
        "types",
        "enums",
        "completeness",
        "observation_state",
        "fixing_state",
        "path_state",
        "realised_state",
        "pending_state",
        "revision_state",
        "transitions",
        "snapshots",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.state"
            if mod == "__init__"
            else f"commodex.instruments.observables.state.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_35_1_all_seven_orthogonal_dimensions_and_transitions() -> None:
    # Verify exact Section 35.1 dimension values
    assert {e.value for e in AvailabilityState} == {"pending", "available", "missing"}
    assert {e.value for e in AcceptanceState} == {"unvalidated", "accepted", "rejected"}
    assert {e.value for e in FinalityState} == {"preliminary", "provisional", "final"}
    assert {e.value for e in RevisionState} == {"original", "corrected", "superseded"}
    assert {e.value for e in CompletenessState} == {"empty", "partial", "complete"}
    assert {e.value for e in ProvenanceState} == {"observed", "estimated", "simulated", "derived"}
    assert {e.value for e in ContractualEligibilityState} == {"eligible", "ineligible", "unresolved"}

    # Mapping helpers
    assert availability_from_observation(ObservationAvailability.WITHHELD) is AvailabilityState.MISSING
    assert finality_from_observation_status(ObservationStatus.PROVISIONAL) is FinalityState.PROVISIONAL
    with pytest.raises(ValueError, match="WITHDRAWN"):
        finality_from_observation_status(ObservationStatus.WITHDRAWN)
    assert provenance_from_observation_origin(ObservationOrigin.ASSESSED) is ProvenanceState.OBSERVED
    assert provenance_from_observation_origin(ObservationOrigin.FORECAST) is ProvenanceState.ESTIMATED
    assert provenance_from_observation_origin(ObservationOrigin.SIMULATED) is ProvenanceState.SIMULATED
    assert provenance_from_observation_origin(ObservationOrigin.CALCULATED) is ProvenanceState.DERIVED

    # Lifecycle of a single observation's informational state: pending -> preliminary -> final -> corrected
    s0 = build_observation_state(
        state_id="st-1",
        requirement_id="req-1",
        observable_reference="BENCHMARK.CRUDE.DAILY",
        as_of=_utc(2026, 7, 1, 9),
        availability=AvailabilityState.PENDING,
        due_at=_utc(2026, 7, 1, 17),
    )
    assert s0.state.completeness is CompletenessState.EMPTY
    assert not s0.state.is_contractually_ready_provisional

    prelim_vec = ObservationStateVector(
        availability=AvailabilityState.AVAILABLE,
        acceptance=AcceptanceState.ACCEPTED,
        finality=FinalityState.PRELIMINARY,
        revision=RevisionState.ORIGINAL,
        completeness=CompletenessState.COMPLETE,
        provenance=ProvenanceState.OBSERVED,
        contractual_eligibility=ContractualEligibilityState.ELIGIBLE,
    )
    s1 = transition_observation_state(
        s0,
        transition_id="tr-1",
        target_state=prelim_vec,
        transitioned_at=_utc(2026, 7, 1, 16),
        reason="Preliminary benchmark published and accepted",
        observation_id="obs-1-v0",
    )
    assert s1.state.is_contractually_ready_provisional is True
    assert s1.state.is_contractually_ready_final is False
    assert s1.transitions[-1].transition_kind is StateTransitionKind.COMPOSITE_UPDATE

    final_vec = ObservationStateVector(
        availability=AvailabilityState.AVAILABLE,
        acceptance=AcceptanceState.ACCEPTED,
        finality=FinalityState.FINAL,
        revision=RevisionState.ORIGINAL,
        completeness=CompletenessState.COMPLETE,
        provenance=ProvenanceState.OBSERVED,
        contractual_eligibility=ContractualEligibilityState.ELIGIBLE,
    )
    s2 = transition_observation_state(
        s1,
        transition_id="tr-2",
        target_state=final_vec,
        transitioned_at=_utc(2026, 7, 2, 8),
        reason="Benchmark finalised",
    )
    assert s2.state.is_contractually_ready_final is True
    assert s2.transitions[-1].transition_kind is StateTransitionKind.FINALITY_CHANGE

    # Illegal transitions must be rejected
    # 1) Finality downgrade without revision
    assert validate_state_transition(final_vec, prelim_vec)
    with pytest.raises(ObservationStateTransitionError, match="Finality cannot regress"):
        apply_state_transition(
            transition_id="tr-bad-1",
            target_id="req-1",
            before=final_vec,
            after=prelim_vec,
            transitioned_at=_utc(2026, 7, 2, 9),
            reason="Illegal downgrade",
        )

    # 2) Simulated cannot silently mutate in-place to Observed
    sim_vec = ObservationStateVector(
        availability=AvailabilityState.AVAILABLE,
        acceptance=AcceptanceState.UNVALIDATED,
        finality=FinalityState.PRELIMINARY,
        revision=RevisionState.ORIGINAL,
        completeness=CompletenessState.PARTIAL,
        provenance=ProvenanceState.SIMULATED,
        contractual_eligibility=ContractualEligibilityState.INELIGIBLE,
    )
    with pytest.raises(ObservationStateTransitionError, match="Cannot mutate provenance"):
        apply_state_transition(
            transition_id="tr-bad-2",
            target_id="req-1",
            before=sim_vec,
            after=prelim_vec,
            transitioned_at=_utc(2026, 7, 2, 9),
            reason="Illegal provenance rewrite",
        )

    # 3) Superseded is terminal
    sup_vec = ObservationStateVector(
        availability=AvailabilityState.AVAILABLE,
        acceptance=AcceptanceState.ACCEPTED,
        finality=FinalityState.FINAL,
        revision=RevisionState.SUPERSEDED,
        completeness=CompletenessState.EMPTY,
        provenance=ProvenanceState.OBSERVED,
        contractual_eligibility=ContractualEligibilityState.INELIGIBLE,
    )
    assert validate_state_transition(sup_vec, final_vec)

    # Validation catches contradictions (missing+accepted, simulated+eligible, corrected@rev0)
    bad_vec = ObservationStateVector(
        availability=AvailabilityState.MISSING,
        acceptance=AcceptanceState.ACCEPTED,
        provenance=ProvenanceState.SIMULATED,
        contractual_eligibility=ContractualEligibilityState.ELIGIBLE,
        completeness=CompletenessState.COMPLETE,
    )
    rep = validate_state_vector(bad_vec)
    assert not rep.is_valid
    codes = {i.code for i in rep.errors}
    assert "UNAVAILABLE_ACCEPTED" in codes
    assert "NON_REALISED_CONTRACTUALLY_ELIGIBLE" in codes
    assert "COMPLETE_WITHOUT_AVAILABILITY" in codes
    assert validate_observation_state(s2).is_valid


def test_completeness_realised_pending_fixing_path_revisions_and_snapshots() -> None:
    # Build a 3-entry FixingSeries: 1 FINAL, 1 PRELIMINARY (corrected), 1 REJECTED
    k1 = ObservationKey(observation_date=date(2026, 7, 1))
    k2 = ObservationKey(observation_date=date(2026, 7, 2))
    k3 = ObservationKey(observation_date=date(2026, 7, 3))
    r1 = FixingRequirement(
        requirement_id="fx-req-1",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_key=k1,
        required_unit="USD/MMBtu",
        required_currency="USD",
        weight=Decimal("1"),
    )
    r2 = FixingRequirement(
        requirement_id="fx-req-2",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_key=k2,
        required_unit="USD/MMBtu",
        required_currency="USD",
        weight=Decimal("1"),
    )
    r3 = FixingRequirement(
        requirement_id="fx-req-3",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_key=k3,
        required_unit="USD/MMBtu",
        required_currency="USD",
        weight=Decimal("2"),
    )
    rec1 = FixingRecord(
        fixing_id="fix-1",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_key=k1,
        value=Decimal("3.20"),
        unit="USD/MMBtu",
        currency="USD",
        classification=FixingClassification.FINAL,
        status=ObservationStatus.FINAL,
        origin=ObservationOrigin.ASSESSED,
        published_at=_utc(2026, 7, 1, 18),
        available_at=_utc(2026, 7, 1, 18),
    )
    rec2 = FixingRecord(
        fixing_id="fix-2-v1",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_key=k2,
        value=Decimal("3.35"),
        unit="USD/MMBtu",
        currency="USD",
        classification=FixingClassification.PRELIMINARY,
        status=ObservationStatus.PRELIMINARY,
        origin=ObservationOrigin.OBSERVED,
        published_at=_utc(2026, 7, 2, 18),
        available_at=_utc(2026, 7, 2, 18),
        revision=1,
        supersedes_fixing_id="fix-2-v0",
    )
    rec3_bad = FixingRecord(
        fixing_id="fix-3-bad",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_key=k3,
        value=Decimal("3.50"),
        unit="EUR/MWh",
        currency="EUR",
        classification=FixingClassification.REJECTED,
        status=ObservationStatus.FINAL,
        origin=ObservationOrigin.OBSERVED,
        published_at=_utc(2026, 7, 3, 18),
        available_at=_utc(2026, 7, 3, 18),
    )

    series = FixingSeries(
        series_id="swap-jul-2026",
        observable_reference="BENCHMARK.GAS.DAILY",
        as_of=_utc(2026, 7, 3, 19),
        entries=(
            ResolvedFixingEntry(
                requirement=r1,
                classification=FixingClassification.FINAL,
                accepted_record=rec1,
                available_records=(rec1,),
            ),
            ResolvedFixingEntry(
                requirement=r2,
                classification=FixingClassification.PRELIMINARY,
                accepted_record=rec2,
                available_records=(rec2,),
            ),
            ResolvedFixingEntry(
                requirement=r3,
                classification=FixingClassification.REJECTED,
                rejected_candidates=(
                    RejectedCandidate(
                        record=rec3_bad,
                        reason=FixingRejectionReason.UNIT_MISMATCH,
                        detail="Expected USD/MMBtu",
                    ),
                ),
            ),
        ),
    )

    fx_state = build_fixing_state(series, require_final=False)
    assert fx_state.completeness.completeness is CompletenessState.PARTIAL
    assert fx_state.completeness.satisfied_count == 2
    assert fx_state.completeness.final_satisfied_count == 1
    assert fx_state.completeness.rejected_count == 1
    assert fx_state.completeness.weighted_completion_ratio == Decimal("0.5")
    assert validate_fixing_state(fx_state).is_valid

    # Realised vs Pending partition
    realised = extract_realised_state(fx_state.items, as_of=_utc(2026, 7, 3, 19))
    assert len(realised.realised_items) == 2
    assert len(realised.final_realised_items) == 1
    assert len(realised.non_final_realised_items) == 1
    assert not realised.has_only_final_realised

    pending = extract_pending_state(fx_state.items, as_of=_utc(2026, 7, 3, 19))
    assert len(pending.rejected_items) == 1
    assert len(pending.awaiting_finalisation_items) == 1
    assert pending.has_blocking_defects is True

    # Forecast path NEVER claims contractual eligibility or continuous verification
    forecast_path = create_projected_path(
        "fc-1",
        observable_reference="PRICE.POWER.DA",
        points=(
            PathPoint(
                observation_id="fp-1",
                timestamp=_utc(2026, 7, 4, 12),
                value=Decimal("65"),
                unit="EUR/MWh",
                currency="EUR",
                is_realised=False,
            ),
        ),
        unit="EUR/MWh",
        currency="EUR",
        issued_at=_utc(2026, 7, 3, 12),
    )
    fc_state = build_path_state(forecast_path, as_of=_utc(2026, 7, 3, 19))
    assert fc_state.aggregate_state.provenance is ProvenanceState.ESTIMATED
    assert fc_state.aggregate_state.contractual_eligibility is ContractualEligibilityState.INELIGIBLE
    assert fc_state.supports_continuous_verification is False
    assert validate_path_state(fc_state).is_valid

    # Realised continuous-verified path supports continuous verification
    real_path = create_realised_path(
        "rp-1",
        observable_reference="PRICE.CRUDE.CONT",
        points=(
            PathPoint(
                observation_id="rp-pt-1",
                timestamp=_utc(2026, 7, 1, 10),
                value=Decimal("80"),
                unit="USD/bbl",
                currency="USD",
                status=ObservationStatus.FINAL,
            ),
        ),
        unit="USD/bbl",
        currency="USD",
        sampling_density=PathSamplingDensity.CONTINUOUS_VERIFIED,
        is_complete=True,
    )
    rp_state = build_path_state(real_path, as_of=_utc(2026, 7, 3, 19))
    assert rp_state.aggregate_state.completeness is CompletenessState.COMPLETE
    assert rp_state.supports_continuous_verification is True
    assert validate_path_state(rp_state).is_valid

    # Revision lineage tracking + post-final revision detection
    rev0 = create_original_revision_state(
        requirement_id="fx-req-1",
        observable_reference="BENCHMARK.GAS.DAILY",
        observation_id="fix-1",
        finality=FinalityState.FINAL,
        recorded_at=_utc(2026, 7, 1, 18),
    )
    rev1 = record_observation_revision(
        rev0,
        new_observation_id="fix-1-corr",
        finality=FinalityState.FINAL,
        recorded_at=_utc(2026, 7, 4, 10),
        reason="Administrator republished corrected assessment",
    )
    assert rev1.post_final_revision_occurred is True
    assert rev1.superseded_observation_ids == ("fix-1",)
    assert rev1.active_revision_state is RevisionState.CORRECTED
    assert validate_revision_state(rev1).is_valid

    # Snapshots, deterministic fingerprinting, and snapshot diff
    snap_early = create_state_snapshot(
        snapshot_id="snap-1",
        subject_reference="INST.GAS.SWAP.JUL26",
        as_of=_utc(2026, 7, 3, 19),
        scope=StateScope.INSTRUMENT_REQUIREMENTS,
        fixing_states=(fx_state,),
        revision_states=(rev0,),
    )
    snap_early_dup = create_state_snapshot(
        snapshot_id="snap-1-dup",
        subject_reference="INST.GAS.SWAP.JUL26",
        as_of=_utc(2026, 7, 3, 19),
        scope=StateScope.INSTRUMENT_REQUIREMENTS,
        fixing_states=(fx_state,),
        revision_states=(rev0,),
    )
    assert snap_early.fingerprint == snap_early_dup.fingerprint
    assert not snap_early.has_post_final_revisions
    assert validate_state_snapshot(snap_early).is_valid

    # Later snapshot where all 3 requirements are FINAL
    final_items = tuple(
        StateRequirementItem(
            requirement_id=f"fx-req-{i}",
            observable_reference="BENCHMARK.GAS.DAILY",
            observation_id=f"fix-{i}-final",
            weight=Decimal("2") if i == 3 else Decimal("1"),
            state=ObservationStateVector(
                availability=AvailabilityState.AVAILABLE,
                acceptance=AcceptanceState.ACCEPTED,
                finality=FinalityState.FINAL,
                revision=RevisionState.CORRECTED if i == 1 else RevisionState.ORIGINAL,
                completeness=CompletenessState.COMPLETE,
                provenance=ProvenanceState.OBSERVED,
                contractual_eligibility=ContractualEligibilityState.ELIGIBLE,
            ),
        )
        for i in (1, 2, 3)
    )
    comp_final = evaluate_completeness(final_items, require_final=True)
    assert comp_final.is_final_complete is True

    snap_late = create_state_snapshot(
        snapshot_id="snap-2",
        subject_reference="INST.GAS.SWAP.JUL26",
        as_of=_utc(2026, 7, 4, 12),
        scope=StateScope.INSTRUMENT_REQUIREMENTS,
        items=final_items,
        revision_states=(rev1,),
        require_final=True,
    )
    assert snap_late.is_complete is True
    assert snap_late.has_post_final_revisions is True
    assert snap_late.fingerprint != snap_early.fingerprint

    diff = diff_state_snapshots(snap_early, snap_late)
    assert diff.has_changes is True
    assert diff.completeness_before is CompletenessState.PARTIAL
    assert diff.completeness_after is CompletenessState.COMPLETE
    assert diff.newly_final_requirements == ("fx-req-2", "fx-req-3")
