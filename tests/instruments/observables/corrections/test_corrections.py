"""Unit tests for Section 37 — Corrections and revisions (observables/corrections/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.corrections import (
    ContractualRevisionPolicy,
    RequirementBinding,
    RevisionChain,
    RevisionConflictError,
    RevisionConflictKind,
    RevisionCycleError,
    RevisionKind,
    RevisionRecord,
    RevisionResolutionRule,
    build_revision_audit_trail,
    compare_observations,
    create_correction,
    create_restatement,
    get_affected_requirements,
    get_latest_observation,
    get_original_observation,
    get_revision_chain,
    is_superseded,
    is_withdrawn,
    reconcile_revision_runs,
    record_revision,
    resolve_revision,
    supersede_observation,
    validate_revision_chain,
    withdraw_observation,
)
from commodex.instruments.observables.enums import ObservationStatus


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_fourteen_corrections_modules_importable() -> None:
    modules = (
        "__init__",
        "base",
        "types",
        "correction",
        "revision",
        "supersession",
        "withdrawal",
        "restatement",
        "revision_chain",
        "revision_policy",
        "impact_analysis",
        "reconciliation",
        "audit",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.corrections"
            if mod == "__init__"
            else f"commodex.instruments.observables.corrections.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_37_1_all_seven_policies_and_elexon_reconciliation_runs() -> None:
    # Simulate an Elexon BSC metered settlement volume across II -> SF -> R1 -> RF runs
    obs_time = _utc(2026, 7, 1, 13)
    ii = RevisionRecord(
        observation_id="meter-20260701-sp26-II",
        observable_reference="FLOW.POWER.UK.BMU_A.METERED",
        series_key="2026-07-01:SP26",
        revision_number=0,
        revision_kind=RevisionKind.ORIGINAL,
        value=Decimal("100.0"),
        unit="MWh",
        status=ObservationStatus.PRELIMINARY,
        observed_at=obs_time,
        published_at=_utc(2026, 7, 6, 10),
        available_at=_utc(2026, 7, 6, 10),
        settlement_run="II",
    )
    sf = supersede_observation(
        ii,
        new_observation_id="meter-20260701-sp26-SF",
        new_value=Decimal("102.5"),
        published_at=_utc(2026, 7, 22, 10),
        reason="Initial Settlement Run (SF)",
        status=ObservationStatus.FINAL,
        revision_kind=RevisionKind.RECONCILIATION_RUN,
        settlement_run="SF",
    )
    r1 = create_correction(
        sf,
        new_observation_id="meter-20260701-sp26-R1",
        new_value=Decimal("103.0"),
        published_at=_utc(2026, 8, 20, 10),
        reason="First Reconciliation Run (R1)",
        settlement_run="R1",
    ).corrected_record
    rf = create_restatement(
        r1,
        new_observation_id="meter-20260701-sp26-RF",
        new_value=Decimal("102.8"),
        published_at=_utc(2027, 9, 1, 10),
        restatement_scope="Elexon BSC Final Reconciliation",
        reason="Final Reconciliation Run (RF)",
        settlement_run="RF",
    ).restated_record

    chain = get_revision_chain((ii, sf, r1, rf))
    assert validate_revision_chain(chain).is_valid
    assert get_original_observation(chain.records) == ii
    assert get_latest_observation(chain.records) == rf
    assert is_superseded(ii.observation_id, chain.records) is True
    assert is_superseded(rf.observation_id, chain.records) is False

    # Independent observation and publication timestamps preserved
    assert rf.observed_at == obs_time
    assert rf.published_at == _utc(2027, 9, 1, 10)

    # Point-in-time historical reproducibility: as of July 25 2026, only II and SF exist
    pit_july = resolve_revision(
        chain,
        rule=ContractualRevisionPolicy.LATEST_AVAILABLE,
        as_of=_utc(2026, 7, 25, 12),
    )
    assert pit_july.selected_record == sf

    # All 7 Section 37.1 policies:
    # 1. FIRST_PUBLISHED
    p1 = resolve_revision(chain, rule=ContractualRevisionPolicy.FIRST_PUBLISHED)
    assert p1.selected_record == ii

    # 2. LATEST_AVAILABLE
    p2 = resolve_revision(chain, rule=ContractualRevisionPolicy.LATEST_AVAILABLE)
    assert p2.selected_record == rf

    # 3. FINAL_ONLY (as of July 10 only PRELIMINARY II exists -> None; as of July 25 SF exists -> SF)
    p3_early = resolve_revision(
        chain,
        rule=ContractualRevisionPolicy.FINAL_ONLY,
        as_of=_utc(2026, 7, 10, 12),
    )
    assert p3_early.selected_record is None
    p3_sf = resolve_revision(
        chain,
        rule=ContractualRevisionPolicy.FINAL_ONLY,
        as_of=_utc(2026, 7, 25, 12),
    )
    assert p3_sf.selected_record == sf

    # 4. PINNED_REVISION
    p4 = resolve_revision(
        chain,
        rule=RevisionResolutionRule(
            policy=ContractualRevisionPolicy.PINNED_REVISION,
            pinned_observation_id=r1.observation_id,
        ),
    )
    assert p4.selected_record == r1

    # 5. CONTRACTUAL_CUTOFF (cutoff at Aug 1 2026 -> selects SF, ignores R1 and RF)
    p5 = resolve_revision(
        chain,
        rule=RevisionResolutionRule(
            policy=ContractualRevisionPolicy.CONTRACTUAL_CUTOFF,
            contractual_cutoff=_utc(2026, 8, 1, 0),
        ),
    )
    assert p5.selected_record == sf
    assert tuple(r.observation_id for r in p5.ignored_late_revisions) == (r1.observation_id, rf.observation_id)

    # 6. REOPEN_SETTLEMENT (exposes RF + reopen_settlement_signal=True, NEVER mutates settled contract!)
    p6 = resolve_revision(
        chain,
        rule=RevisionResolutionRule(
            policy=ContractualRevisionPolicy.REOPEN_SETTLEMENT,
            settlement_already_determined=True,
            settled_observation_id=sf.observation_id,
        ),
    )
    assert p6.selected_record == rf
    assert p6.reopen_settlement_signal is True
    assert p6.mutated_settled_contract is False

    # 7. IGNORE_LATE_CORRECTION (retains SF after settlement determined, reports R1 & RF ignored)
    p7 = resolve_revision(
        chain,
        rule=RevisionResolutionRule(
            policy=ContractualRevisionPolicy.IGNORE_LATE_CORRECTION,
            settlement_already_determined=True,
            settled_observation_id=sf.observation_id,
        ),
    )
    assert p7.selected_record == sf
    assert p7.reopen_settlement_signal is False
    assert p7.mutated_settled_contract is False
    assert len(p7.ignored_late_revisions) == 2

    # Reconciliation across runs II -> SF -> R1 -> RF
    recon = reconcile_revision_runs(chain, baseline_run="II", target_run="RF")
    assert recon.run_sequence == ("II", "SF", "R1", "RF")
    assert [s.step_delta for s in recon.step_deltas] == [Decimal("2.5"), Decimal("0.5"), Decimal("-0.2")]
    assert recon.cumulative_delta == Decimal("2.8")
    assert recon.has_net_change is True

    # Audit trail preserves full lineage and deterministic fingerprint
    trail = build_revision_audit_trail(chain)
    assert len(trail.entries) == 4
    assert trail.original_observation_id == ii.observation_id
    assert trail.latest_observation_id == rf.observation_id
    assert len(trail.supersession_links) == 3


def test_section_37_3_idempotency_conflicts_cycles_withdrawal_and_impact_analysis() -> None:
    orig = RevisionRecord(
        observation_id="bench-v0",
        observable_reference="BENCHMARK.CRUDE.DATED",
        series_key="2026-07-01",
        revision_number=0,
        revision_kind=RevisionKind.ORIGINAL,
        value=Decimal("82.00"),
        unit="USD/bbl",
        currency="USD",
        status=ObservationStatus.FINAL,
        observed_at=_utc(2026, 7, 1, 16),
        published_at=_utc(2026, 7, 1, 18),
        idempotency_key="idem-bench-v0",
    )

    # Idempotent ingestion of identical record succeeds without duplicating
    ing1 = record_revision((), orig)
    assert not ing1.was_idempotent_duplicate
    ing2 = record_revision(ing1.records, orig)
    assert ing2.was_idempotent_duplicate is True
    assert ing2.chain_length == 1

    # Conflicting duplicate with same ID but different value raises RevisionConflictError
    tampered = RevisionRecord(
        observation_id="bench-v0",
        observable_reference="BENCHMARK.CRUDE.DATED",
        series_key="2026-07-01",
        revision_number=0,
        revision_kind=RevisionKind.ORIGINAL,
        value=Decimal("82.50"),
        unit="USD/bbl",
        currency="USD",
        status=ObservationStatus.FINAL,
        observed_at=_utc(2026, 7, 1, 16),
        published_at=_utc(2026, 7, 1, 18),
    )
    with pytest.raises(RevisionConflictError) as exc_dup:
        record_revision(ing1.records, tampered)
    assert exc_dup.value.conflict_kind is RevisionConflictKind.DUPLICATE_ID_MISMATCH

    # Valid correction + forked supersession conflict detection
    corr1 = create_correction(
        orig,
        new_observation_id="bench-v1",
        new_value=Decimal("82.40"),
        published_at=_utc(2026, 7, 2, 9),
        reason="Assessor republication",
    ).corrected_record
    ing3 = record_revision(ing1.records, corr1)
    assert ing3.chain_length == 2

    fork = RevisionRecord(
        observation_id="bench-v1-fork",
        observable_reference="BENCHMARK.CRUDE.DATED",
        series_key="2026-07-01",
        revision_number=2,
        revision_kind=RevisionKind.CORRECTION,
        value=Decimal("82.60"),
        unit="USD/bbl",
        currency="USD",
        status=ObservationStatus.CORRECTED,
        published_at=_utc(2026, 7, 2, 10),
        supersedes_observation_id="bench-v0",
    )
    with pytest.raises(RevisionConflictError) as exc_fork:
        record_revision(ing3.records, fork)
    assert exc_fork.value.conflict_kind is RevisionConflictKind.FORKED_SUPERSESSION

    # Cycle detection (self-cycle and 2-node cycle)
    with pytest.raises(RevisionCycleError):
        RevisionRecord(
            observation_id="cyc-self",
            observable_reference="BENCHMARK.CRUDE.DATED",
            series_key="2026-07-01",
            revision_number=0,
            value=Decimal("80"),
            published_at=_utc(2026, 7, 1, 18),
            supersedes_observation_id="cyc-self",
        )

    cyc_a = RevisionRecord(
        observation_id="cyc-a",
        observable_reference="BENCHMARK.CRUDE.DATED",
        series_key="2026-07-01",
        revision_number=0,
        value=Decimal("80"),
        published_at=_utc(2026, 7, 1, 18),
        supersedes_observation_id="cyc-b",
    )
    cyc_b = RevisionRecord(
        observation_id="cyc-b",
        observable_reference="BENCHMARK.CRUDE.DATED",
        series_key="2026-07-01",
        revision_number=1,
        value=Decimal("81"),
        published_at=_utc(2026, 7, 2, 18),
        supersedes_observation_id="cyc-a",
    )
    with pytest.raises(RevisionCycleError):
        RevisionChain(
            observable_reference="BENCHMARK.CRUDE.DATED",
            series_key="2026-07-01",
            records=(cyc_a, cyc_b),
        )
    assert not validate_revision_chain((cyc_a, cyc_b)).is_valid

    # Compare observations & impact analysis across two bindings (one reopens, one ignores late corrections)
    comp = compare_observations(orig, corr1)
    assert comp.value_delta == Decimal("0.40")
    assert comp.status_changed is True

    before_chain = get_revision_chain((orig,))
    after_chain = before_chain.append(corr1)
    bindings = (
        RequirementBinding(
            requirement_id="req-reopen",
            instrument_reference="SWAP.BRENT.JUL26",
            observable_reference="BENCHMARK.CRUDE.DATED",
            series_key="2026-07-01",
            resolution_rule=RevisionResolutionRule(
                policy=ContractualRevisionPolicy.REOPEN_SETTLEMENT,
                settlement_already_determined=True,
                settled_observation_id="bench-v0",
            ),
        ),
        RequirementBinding(
            requirement_id="req-ignore",
            instrument_reference="SWAP.BRENT.FIXED_CUTOFF",
            observable_reference="BENCHMARK.CRUDE.DATED",
            series_key="2026-07-01",
            resolution_rule=RevisionResolutionRule(
                policy=ContractualRevisionPolicy.IGNORE_LATE_CORRECTION,
                settlement_already_determined=True,
                settled_observation_id="bench-v0",
            ),
        ),
    )
    affected = get_affected_requirements(bindings, before_chain=before_chain, after_chain=after_chain)
    assert len(affected) == 1
    assert affected[0].requirement_id == "req-reopen"
    assert affected[0].value_delta == Decimal("0.40")
    assert affected[0].reopen_settlement_signal is True
    assert affected[0].mutated_settled_contract is False

    # Append-only withdrawal preserves original history while marking latest withdrawn
    wd = withdraw_observation(
        corr1,
        withdrawal_observation_id="bench-v2-wd",
        withdrawn_at=_utc(2026, 7, 3, 9),
        reason="Benchmark publication retracted due to erroneous trade report",
    )
    chain_wd = after_chain.append(wd.withdrawal_entry)
    assert is_withdrawn(chain_wd.records) is True
    assert is_withdrawn(chain_wd.records, as_of=_utc(2026, 7, 2, 12)) is False
    assert get_original_observation(chain_wd.records) == orig
    assert get_latest_observation(chain_wd.records, include_withdrawn=False) is None
    assert validate_revision_chain(chain_wd).is_valid
