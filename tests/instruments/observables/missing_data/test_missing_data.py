"""Unit tests for Section 39 — Missing-data policies (observables/missing_data/)."""

from __future__ import annotations

import importlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.missing_data import (
    ContractualPolicyViolationError,
    CoverageThresholdPolicy,
    DataSlot,
    FallbackChain,
    FallbackStep,
    InterpolationMethod,
    LookaheadBiasError,
    ManualResolutionDecision,
    MissingDataCause,
    MissingDataContext,
    MissingDataError,
    MissingDataStrategy,
    StaleDataTreatment,
    SubstituteValue,
    ValueResolutionCategory,
    apply_backward_fill,
    apply_defer_policy,
    apply_error_policy,
    apply_estimate,
    apply_fallback_chain,
    apply_forward_fill,
    apply_interpolation,
    apply_skip_policy,
    apply_substitution,
    build_missing_data_diagnostics,
    classify_missing_slots,
    detect_missing_data,
    evaluate_coverage_thresholds,
    handle_stale_slots,
    validate_missing_data_resolution,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_sixteen_missing_data_modules_importable() -> None:
    modules = (
        "__init__",
        "types",
        "detection",
        "classification",
        "error",
        "defer",
        "skip",
        "forward_fill",
        "backward_fill",
        "interpolation",
        "substitution",
        "fallback",
        "stale_data",
        "coverage_thresholds",
        "diagnostics",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.missing_data"
            if mod == "__init__"
            else f"commodex.instruments.observables.missing_data.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_39_2_strict_contractual_defaults_and_anti_lookahead_guards() -> None:
    slots = (
        DataSlot(
            slot_id="d1",
            observable_reference="BENCHMARK.CRUDE.DATED",
            timestamp=_utc(2026, 7, 1),
            value=Decimal("80.00"),
            unit="USD/bbl",
            currency="USD",
        ),
        DataSlot(
            slot_id="d2",
            observable_reference="BENCHMARK.CRUDE.DATED",
            timestamp=_utc(2026, 7, 2),
            value=None,
            unit="USD/bbl",
            currency="USD",
            due_at=_utc(2026, 7, 2, 18),
        ),
        DataSlot(
            slot_id="d3",
            observable_reference="BENCHMARK.CRUDE.DATED",
            timestamp=_utc(2026, 7, 3),
            value=Decimal("84.00"),
            unit="USD/bbl",
            currency="USD",
        ),
    )

    # 1. Default policy for contractual fixings is strict ERROR
    with pytest.raises(MissingDataError, match="d2"):
        apply_fallback_chain(slots, context=MissingDataContext.CONTRACTUAL_FIXING)

    # 2. Forward-fill is PROHIBITED for physical settlement / contractual fixings without explicit contract authorisation
    with pytest.raises(ContractualPolicyViolationError, match="FORWARD_FILL"):
        apply_forward_fill(slots, context=MissingDataContext.PHYSICAL_SETTLEMENT)

    # 3. Skip is PROHIBITED for contractual fixings without contract_permits_skip=True
    with pytest.raises(ContractualPolicyViolationError, match="SKIP"):
        apply_skip_policy(slots, context=MissingDataContext.CONTRACTUAL_FIXING)

    # 4. Backward fill and interpolation require explicit allow_lookahead=True and are blocked in historical backtests/contractual contexts
    with pytest.raises(LookaheadBiasError, match="allow_lookahead=True"):
        apply_backward_fill(slots, context=MissingDataContext.ANALYTICAL_RESEARCH)
    with pytest.raises(ContractualPolicyViolationError, match="BACKWARD_FILL"):
        apply_backward_fill(slots, allow_lookahead=True, context=MissingDataContext.HISTORICAL_BACKTEST)
    with pytest.raises(LookaheadBiasError, match="allow_lookahead=True"):
        apply_interpolation(slots, context=MissingDataContext.ANALYTICAL_RESEARCH)

    # 5. Authorised analytical interpolation flags introduces_lookahead_bias=True & ANALYTICAL_IMPUTATION
    interp = apply_interpolation(
        slots,
        method=InterpolationMethod.TIME_WEIGHTED_LINEAR,
        allow_lookahead=True,
        context=MissingDataContext.ANALYTICAL_RESEARCH,
    )
    assert interp[1].value == Decimal("82.00")
    assert interp[1].resolution_category is ValueResolutionCategory.ANALYTICAL_IMPUTATION
    assert interp[1].introduces_lookahead_bias is True
    assert interp[1].source_slot_ids == ("d1", "d3")

    # Validation catches look-ahead & analytical imputation when checked under contractual fixing context!
    v_rep = validate_missing_data_resolution(interp, context=MissingDataContext.CONTRACTUAL_FIXING)
    assert not v_rep.is_valid
    codes = {i.code for i in v_rep.errors}
    assert "PROHIBITED_LOOKAHEAD_BIAS" in codes
    assert "NON_CONTRACTUAL_FILL_IN_SETTLEMENT" in codes


def test_section_39_1_all_nine_strategies_epistemology_thresholds_and_stale_handling() -> None:
    assert {s.value for s in MissingDataStrategy} == {
        "error",
        "defer",
        "skip",
        "forward_fill",
        "backward_fill",
        "interpolate",
        "substitute",
        "estimate",
        "manual_resolution",
    }

    slots = (
        DataSlot(
            slot_id="s1",
            observable_reference="BENCHMARK.GAS.HUB",
            timestamp=_utc(2026, 7, 1),
            value=Decimal("3.00"),
            unit="USD/MMBtu",
            currency="USD",
        ),
        DataSlot(
            slot_id="s2",
            observable_reference="BENCHMARK.GAS.HUB",
            timestamp=_utc(2026, 7, 2),
            value=None,
            unit="USD/MMBtu",
            currency="USD",
        ),
        DataSlot(
            slot_id="s3",
            observable_reference="BENCHMARK.GAS.HUB",
            timestamp=_utc(2026, 7, 3),
            value=None,
            unit="USD/MMBtu",
            currency="USD",
        ),
        DataSlot(
            slot_id="s4",
            observable_reference="BENCHMARK.GAS.HUB",
            timestamp=_utc(2026, 7, 4),
            value=None,
            unit="USD/MMBtu",
            currency="USD",
        ),
        DataSlot(
            slot_id="s5",
            observable_reference="BENCHMARK.GAS.HUB",
            timestamp=_utc(2026, 7, 5),
            value=Decimal("3.40"),
            unit="USD/MMBtu",
            currency="USD",
            is_stale=True,
        ),
        DataSlot(
            slot_id="s6",
            observable_reference="BENCHMARK.GAS.HUB",
            timestamp=_utc(2026, 7, 6),
            value=None,
            unit="USD/MMBtu",
            currency="USD",
            due_at=_utc(2026, 7, 7, 12),
        ),
    )

    # Stale slot turned into missing with cause=STALE
    norm_slots = handle_stale_slots(slots, treatment=StaleDataTreatment.TREAT_AS_MISSING)
    assert norm_slots[4].is_missing is True
    assert norm_slots[4].cause is MissingDataCause.STALE

    # Detection & classification
    det = detect_missing_data(norm_slots, as_of=_utc(2026, 7, 6, 10))
    assert det.missing_count == 5
    assert det.not_yet_due_count == 1
    assert det.max_consecutive_missing == 5
    classified = classify_missing_slots(norm_slots, as_of=_utc(2026, 7, 6, 10))
    causes = {c.slot_id: c.cause for c in classified}
    assert causes["s5"] is MissingDataCause.STALE
    assert causes["s6"] is MissingDataCause.NOT_YET_DUE

    # Waterfall demonstrating EVERY epistemological category stays strictly distinct after normalisation:
    # s1: OBSERVED_ORIGINAL
    # s2: CONTRACTUAL_FALLBACK (via SUBSTITUTE)
    # s3: MODEL_PROJECTION (via ESTIMATE)
    # s4: SYNTHETIC_SCENARIO (via ESTIMATE with SYNTHETIC_SCENARIO)
    # s5: CONTRACTUAL_FALLBACK (via MANUAL_RESOLUTION)
    # s6: UNRESOLVED_MISSING (via DEFER)
    chain = FallbackChain(
        steps=(
            FallbackStep(strategy=MissingDataStrategy.SUBSTITUTE),
            FallbackStep(strategy=MissingDataStrategy.ESTIMATE),
            FallbackStep(strategy=MissingDataStrategy.MANUAL_RESOLUTION),
            FallbackStep(strategy=MissingDataStrategy.DEFER),
        )
    )
    resolved = apply_fallback_chain(
        norm_slots,
        chain=chain,
        context=MissingDataContext.ANALYTICAL_RESEARCH,
        substitutes={
            "s2": SubstituteValue(
                substitute_id="sub-hub-b",
                substitute_observable_reference="BENCHMARK.GAS.HUB_BACKUP",
                value=Decimal("3.10"),
                unit="USD/MMBtu",
                currency="USD",
                resolution_category=ValueResolutionCategory.CONTRACTUAL_FALLBACK,
            )
        },
        estimates={
            "s3": SubstituteValue(
                substitute_id="mod-proj-1",
                substitute_observable_reference="MODEL.GAS.CURVE",
                value=Decimal("3.20"),
                unit="USD/MMBtu",
                currency="USD",
                resolution_category=ValueResolutionCategory.MODEL_PROJECTION,
                reason="Model curve projection",
            ),
            "s4": SubstituteValue(
                substitute_id="scen-stress-1",
                substitute_observable_reference="SCENARIO.GAS.HIGH",
                value=Decimal("4.50"),
                unit="USD/MMBtu",
                currency="USD",
                resolution_category=ValueResolutionCategory.SYNTHETIC_SCENARIO,
                reason="Synthetic stress scenario",
            ),
        },
        manual_decisions={
            "s5": ManualResolutionDecision(
                decision_id="dec-ops-42",
                decided_by="settlement_committee",
                value=Decimal("3.35"),
                resolution_category=ValueResolutionCategory.CONTRACTUAL_FALLBACK,
                reason="Committee confirmed fallback settlement print",
            )
        },
    )

    cats = [p.resolution_category for p in resolved]
    assert cats == [
        ValueResolutionCategory.OBSERVED_ORIGINAL,
        ValueResolutionCategory.CONTRACTUAL_FALLBACK,
        ValueResolutionCategory.MODEL_PROJECTION,
        ValueResolutionCategory.SYNTHETIC_SCENARIO,
        ValueResolutionCategory.CONTRACTUAL_FALLBACK,
        ValueResolutionCategory.UNRESOLVED_MISSING,
    ]
    assert resolved[5].is_pending is True

    # Diagnostics keep every epistemological bucket strictly separate
    diag = build_missing_data_diagnostics(resolved)
    assert diag.observed_original_count == 1
    assert diag.contractual_fallback_count == 2
    assert diag.model_projection_count == 1
    assert diag.synthetic_scenario_count == 1
    assert diag.unresolved_missing_count == 1

    # Coverage thresholds catch low raw observed ratio
    cov_res = evaluate_coverage_thresholds(
        resolved,
        policy=CoverageThresholdPolicy(min_observed_ratio=Decimal("0.8"), max_unresolved_ratio=Decimal("0")),
    )
    assert cov_res.passes is False
    assert len(cov_res.breaches) >= 2

    # Direct strategy helpers: defer, skip (analytical), forward_fill (analytical), backward_fill (authorised), error
    assert apply_defer_policy(slots[:2])[1].is_pending is True
    assert apply_skip_policy(slots[:2], context=MissingDataContext.ANALYTICAL_RESEARCH).skipped_slot_ids == ("s2",)
    ff = apply_forward_fill(slots[:2], max_fill_age=timedelta(days=2), context=MissingDataContext.ANALYTICAL_RESEARCH)
    assert ff[1].value == Decimal("3.00")
    assert ff[1].resolution_category is ValueResolutionCategory.ANALYTICAL_IMPUTATION
    bf = apply_backward_fill(
        (slots[1], slots[0]),
        allow_lookahead=True,
        context=MissingDataContext.ANALYTICAL_RESEARCH,
    )
    assert bf[0].value == Decimal("3.00")
    assert bf[0].introduces_lookahead_bias is True
    assert apply_error_policy((slots[0],))[0].value == Decimal("3.00")
    assert apply_substitution(slots[:2], substitutes={})[1].is_unresolved is True
    assert apply_estimate(slots[:2], estimates={})[1].is_unresolved is True
