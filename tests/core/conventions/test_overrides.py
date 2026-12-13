"""Comprehensive tests for commodex.core.conventions.overrides (Sections 3.1-3.7)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
import threading

import pytest

from commodex.core.conventions import (
    ConventionFamily,
    ConventionRegistry,
    ConventionSpec,
    overrides,
)
from commodex.core.conventions.overrides import (
    OverrideApplicationError,
    OverrideConflictError,
    OverrideControlPolicy,
    OverrideOperation,
    OverridePolicyConfig,
    OverridePolicyViolationError,
    OverrideScope,
    active_temporary_overrides,
    apply_override,
    apply_overrides,
    compose_overrides,
    create_override,
    detect_override_conflicts,
    diff_conventions,
    freeze_override_set,
    get_override_history,
    merge_overrides,
    preview_override,
    remove_override,
    resolve_override_priority,
    revert_override,
    temporary_override,
    validate_override,
)
from commodex.core.conventions.resolution import ResolutionCache, ResolutionContext, resolve_payment
from commodex.core.conventions.validation import ConventionValidationError


def _base_spec() -> ConventionSpec:
    return ConventionSpec(
        convention_id="STD.GAS.CONTRACT",
        family=ConventionFamily.SETTLEMENT,
        version="1",
        parameters={
            "payment_lag_days": 5,
            "averaging_method": "equal_weighted",
            "currency": "USD",
            "benchmark_id": "STD_GAS_BENCH",
            "delivery_location": "HENRY_HUB",
            "day_count": "ACT/360",
            "calendar_id": "USNY",
            "tolerance": {"minus_pct": Decimal("0.05"), "plus_pct": Decimal("0.05")},
            "permitted_locations": ("HENRY_HUB",),
            "allow_netting": True,
        },
    )


def test_all_six_override_operations_and_immutability_and_examples():
    orig = _base_spec()
    orig_snapshot = dict(orig.parameters)

    # All 14 scopes exist
    assert len(OverrideScope) == 14

    ovs = (
        # REPLACE scalar (Section 3.6 examples)
        create_override(
            override_id="OV-LAG",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="payment_lag_days",
            operation=OverrideOperation.REPLACE,
            value=10,
            scope=OverrideScope.CONTRACT,
            reason="Bilateral Net-10 business days",
        ),
        create_override(
            override_id="OV-AVG",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="averaging_method",
            operation=OverrideOperation.REPLACE,
            value="quantity_weighted",
            scope=OverrideScope.CONTRACT,
        ),
        create_override(
            override_id="OV-CCY",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="currency",
            operation=OverrideOperation.REPLACE,
            value="EUR",
            scope=OverrideScope.COUNTERPARTY,
        ),
        # MERGE nested mapping (bilateral asymmetric tolerance)
        create_override(
            override_id="OV-TOL",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="tolerance",
            operation=OverrideOperation.MERGE,
            value={"plus_pct": Decimal("0.10"), "option_holder": "buyer"},
            scope=OverrideScope.CONTRACT,
        ),
        # ADD to tuple sequence (alternative terminal)
        create_override(
            override_id="OV-LOC-ADD",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="permitted_locations",
            operation=OverrideOperation.ADD,
            value="SABINE_PASS",
            scope=OverrideScope.CONTRACT,
        ),
        # DISABLE boolean flag
        create_override(
            override_id="OV-NET-DISABLE",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="allow_netting",
            operation=OverrideOperation.DISABLE,
            scope=OverrideScope.CONTRACT,
        ),
        # ADD new field, then REMOVE it via higher-scope TRANSACTION override
        create_override(
            override_id="OV-TEMP-ADD",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="temp_tag",
            operation=OverrideOperation.ADD,
            value="DRAFT",
            scope=OverrideScope.CONTRACT,
        ),
        create_override(
            override_id="OV-TEMP-REM",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="temp_tag",
            operation=OverrideOperation.REMOVE,
            scope=OverrideScope.TRANSACTION,
        ),
        # RESET an earlier override back to original baseline!
        create_override(
            override_id="OV-DC-CHANGE",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="day_count",
            operation=OverrideOperation.REPLACE,
            value="ACT/365F",
            scope=OverrideScope.CONTRACT,
            priority=1,
        ),
        create_override(
            override_id="OV-DC-RESET",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="day_count",
            operation=OverrideOperation.RESET,
            scope=OverrideScope.TRANSACTION,
            priority=2,
        ),
    )

    res = apply_overrides(orig, ovs)
    # Original convention MUST be completely untouched
    assert dict(orig.parameters) == orig_snapshot
    assert res.resolved_convention is not orig

    p = res.resolved_convention.parameters
    assert p["payment_lag_days"] == 10
    assert p["averaging_method"] == "quantity_weighted"
    assert p["currency"] == "EUR"
    assert p["tolerance"]["minus_pct"] == Decimal("0.05")
    assert p["tolerance"]["plus_pct"] == Decimal("0.10")
    assert p["tolerance"]["option_holder"] == "buyer"
    assert p["permitted_locations"] == ("HENRY_HUB", "SABINE_PASS")
    assert p["allow_netting"] is False
    assert "temp_tag" not in p
    assert p["day_count"] == "ACT/360"  # reset back to baseline!

    # Overridden vs inherited field tracking
    assert res.is_field_overridden("payment_lag_days") is True
    assert res.is_field_overridden("benchmark_id") is False
    assert res.is_field_overridden("day_count") is False  # was reset!

    # History & diff
    hist = get_override_history(res, field_path="payment_lag_days")
    assert len(hist) == 1
    assert hist[0].before_value == 5 and hist[0].after_value == 10
    diffs = diff_conventions(orig, res.resolved_convention)
    assert any(d.field_path == ("payment_lag_days",) and d.change_type == "modified" for d in diffs)

    # Revert one override cleanly without mutating original or result
    reverted = revert_override(res, "OV-LAG")
    assert reverted.resolved_convention.parameters["payment_lag_days"] == 5
    assert reverted.resolved_convention.parameters["currency"] == "EUR"
    assert reverted.fingerprint != res.fingerprint


def test_policies_protected_fields_mandatory_revalidation_and_conflicts():
    orig = _base_spec()

    # Protected/immutable fields rejected
    bad_id_ov = create_override(
        override_id="OV-BAD-ID",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="convention_id",
        value="HACKED",
    )
    with pytest.raises(OverridePolicyViolationError, match="Protected/immutable"):
        apply_override(orig, bad_id_ov)

    # Mandatory convention cannot be overridden by default
    mandatory_spec = ConventionSpec(
        convention_id="EXCH.MANDATORY",
        family=ConventionFamily.SETTLEMENT,
        version="1",
        parameters={"mandatory": True, "currency": "USD"},
    )
    ov_m = create_override(
        override_id="OV-M",
        target_convention_id="EXCH.MANDATORY",
        field_path="currency",
        value="EUR",
    )
    with pytest.raises(OverridePolicyViolationError, match="Mandatory convention"):
        apply_override(mandatory_spec, ov_m)

    # DENY, ALLOWLIST, DENYLIST, EXPLICIT_ONLY, RESEARCH_ONLY policies
    ov_lag = create_override(
        override_id="OV-1",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="payment_lag_days",
        value=10,
        scope=OverrideScope.CONTRACT,
    )
    assert validate_override(ov_lag, orig, policy=OverridePolicyConfig(policy=OverrideControlPolicy.DENY))
    assert validate_override(
        ov_lag,
        orig,
        policy=OverridePolicyConfig(
            policy=OverrideControlPolicy.ALLOWLIST,
            allowed_fields=frozenset({("currency",)}),
        ),
    )
    assert not validate_override(
        ov_lag,
        orig,
        policy=OverridePolicyConfig(
            policy=OverrideControlPolicy.ALLOWLIST,
            allowed_fields=frozenset({("payment_lag_days",)}),
        ),
    )
    assert validate_override(
        ov_lag,
        orig,
        policy=OverridePolicyConfig(
            policy=OverrideControlPolicy.DENYLIST,
            denied_fields=frozenset({("payment_lag_days",)}),
        ),
    )
    assert validate_override(
        ov_lag,
        orig,
        policy=OverridePolicyConfig(
            policy=OverrideControlPolicy.EXPLICIT_ONLY,
            explicit_override_ids=frozenset({"OTHER-ID"}),
        ),
    )
    assert validate_override(
        ov_lag,
        orig,
        policy=OverridePolicyConfig(policy=OverrideControlPolicy.RESEARCH_ONLY),
    )
    scenario_ov = create_override(
        override_id="OV-SCEN",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="payment_lag_days",
        value=15,
        scope=OverrideScope.SCENARIO,
    )
    assert not validate_override(
        scenario_ov,
        orig,
        policy=OverridePolicyConfig(policy=OverrideControlPolicy.RESEARCH_ONLY),
    )

    # Revalidation rejects overrides that produce an invalid ConventionSpec (e.g. non-price price_unit)
    bad_unit = create_override(
        override_id="OV-BAD-UNIT",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="price_unit",
        operation=OverrideOperation.ADD,
        value="NOT_A_VALID_UNIT",
    )
    with pytest.raises(ConventionValidationError):
        apply_override(orig, bad_unit)

    # Conflict detection on identical scope & priority with different values
    c1 = create_override(
        override_id="C1",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="payment_lag_days",
        value=7,
        scope=OverrideScope.CONTRACT,
        priority=10,
    )
    c2 = create_override(
        override_id="C2",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="payment_lag_days",
        value=12,
        scope=OverrideScope.CONTRACT,
        priority=10,
    )
    assert len(detect_override_conflicts([c1, c2])) == 1
    with pytest.raises(OverrideConflictError):
        apply_overrides(orig, [c1, c2])

    # Dry-run preview surfaces conflicts/issues cleanly without raising
    prev = preview_override(orig, [c1, c2])
    assert prev.is_valid is False
    assert len(prev.conflicts) == 1

    good_prev = preview_override(orig, ov_lag)
    assert good_prev.is_valid is True
    assert good_prev.preview_convention is not None
    assert good_prev.preview_convention.parameters["payment_lag_days"] == 10


def test_effective_dated_point_in_time_composition_cache_and_thread_isolation():
    orig = _base_spec()

    ov_2025 = create_override(
        override_id="OV-2025",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="payment_lag_days",
        value=7,
        effective_from=date(2025, 1, 1),
        effective_to=date(2025, 12, 31),
        known_from=datetime(2025, 1, 1, 0, 0, tzinfo=UTC),
    )
    ov_2026 = create_override(
        override_id="OV-2026",
        target_convention_id="STD.GAS.CONTRACT",
        field_path="payment_lag_days",
        value=14,
        effective_from=date(2026, 1, 1),
        effective_to=None,
        known_from=datetime(2026, 3, 1, 0, 0, tzinfo=UTC),
    )

    # Effective-date & point-in-time selection
    r_2025 = apply_overrides(
        orig,
        [ov_2025, ov_2026],
        effective_date=date(2025, 6, 1),
        as_of=datetime(2025, 6, 1, 0, 0, tzinfo=UTC),
    )
    assert r_2025.resolved_convention.parameters["payment_lag_days"] == 7

    # Before 2026-03-01 knowledge cutoff, ov_2026 is NOT yet known!
    r_early_2026 = apply_overrides(
        orig,
        [ov_2025, ov_2026],
        effective_date=date(2026, 2, 1),
        as_of=datetime(2026, 2, 1, 0, 0, tzinfo=UTC),
    )
    assert r_early_2026.resolved_convention.parameters["payment_lag_days"] == 5

    r_late_2026 = apply_overrides(
        orig,
        [ov_2025, ov_2026],
        effective_date=date(2026, 4, 1),
        as_of=datetime(2026, 4, 1, 0, 0, tzinfo=UTC),
    )
    assert r_late_2026.resolved_convention.parameters["payment_lag_days"] == 14

    # Merge, compose, freeze, remove, priority
    merged = merge_overrides([ov_2025], [ov_2026])
    frozen = compose_overrides([ov_2025], [ov_2026], set_id="SET-1")
    assert len(frozen) == 2
    assert frozen.fingerprint == freeze_override_set(merged, set_id="SET-1").fingerprint
    assert len(remove_override(merged, "OV-2025")) == 1

    # ResolutionCache invalidation on override application and temporary_override
    reg = ConventionRegistry()
    reg.register(
        ConventionSpec(
            convention_id="PAY.CACHE",
            family=ConventionFamily.PAYMENT,
            version="1",
            parameters={"commodity": "GAS", "lag_days": 5},
        )
    )
    cache = ResolutionCache()
    resolve_payment(reg, ResolutionContext(commodity="GAS"), cache=cache)
    assert len(cache) == 1
    apply_override(orig, ov_2025, effective_date=date(2025, 6, 1), cache=cache)
    assert len(cache) == 0

    # Concurrent thread isolation for temporary_override
    barrier = threading.Barrier(2)

    def worker(lag_val: int) -> int:
        ov_local = create_override(
            override_id=f"TMP-{lag_val}",
            target_convention_id="STD.GAS.CONTRACT",
            field_path="payment_lag_days",
            value=lag_val,
            scope=OverrideScope.SESSION,
        )
        with temporary_override(ov_local):
            barrier.wait(timeout=5)
            active = active_temporary_overrides()
            assert len(active) == 1 and active[0].override_id == f"TMP-{lag_val}"
            res = apply_overrides(orig, (), include_temporary=True)
            return int(res.resolved_convention.parameters["payment_lag_days"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(worker, 11)
        f2 = pool.submit(worker, 22)
        assert (f1.result(), f2.result()) == (11, 22)
    assert active_temporary_overrides() == ()

    # Verify all 15 required Section 3.4 functions exist
    required = (
        "create_override",
        "validate_override",
        "apply_override",
        "apply_overrides",
        "remove_override",
        "revert_override",
        "merge_overrides",
        "compose_overrides",
        "resolve_override_priority",
        "detect_override_conflicts",
        "preview_override",
        "diff_conventions",
        "freeze_override_set",
        "get_override_history",
        "temporary_override",
    )
    for fn_name in required:
        assert fn_name in overrides.__all__
        assert callable(getattr(overrides, fn_name))
