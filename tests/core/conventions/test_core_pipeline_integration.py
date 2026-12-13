"""Cross-module end-to-end integration tests across all 6 core convention modules (Section 8.1)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
import threading

import pytest

from commodex.core.calendar.exceptions import UnknownCalendarError
from commodex.core.conventions.adapters.custom import CustomConventionProvider
from commodex.core.conventions.adapters.json import JsonConventionProvider
from commodex.core.conventions.enums import ConventionFamily, ConventionScope
from commodex.core.conventions.exceptions import (
    AmbiguousConventionError,
    ConventionDependencyError,
    ConventionValidationError,
    OverrideNotPermittedError,
    wrap_dependency_error,
)
from commodex.core.conventions.overrides import (
    OverrideControlPolicy,
    OverrideOperation,
    OverridePolicyConfig,
    apply_override,
    create_override,
    temporary_override,
)
from commodex.core.conventions.registry import ConventionRegistry
from commodex.core.conventions.resolution import (
    ResolutionCache,
    ResolutionConfig,
    ResolutionContext,
    ResolutionPolicyMode,
    resolve_day_count,
    resolve_settlement,
)
from commodex.core.conventions.serialisation import (
    deserialise_convention,
    from_json,
    serialise_convention,
    to_json,
)
from commodex.core.conventions.types import (
    ConventionMetadata,
    ConventionSource,
    ConventionSpec,
    EffectivePeriod,
)
from commodex.core.conventions.validation import validate_convention
from commodex.core.conventions.versioning import (
    VersionStore,
    create_snapshot,
    get_effective_version,
    get_version_as_of,
    register_version,
    restore_snapshot,
    supersede_version,
)


def _make_spec(
    cid: str,
    *,
    family: ConventionFamily = ConventionFamily.SETTLEMENT,
    version: str = "1.0.0",
    params: dict[str, object] | None = None,
    start: date | None = None,
    end: date | None = None,
    provider: str = "desk",
) -> ConventionSpec:
    return ConventionSpec(
        convention_id=cid,
        family=family,
        version=version,
        parameters=params or {"payment_lag_days": 5, "settlement_currency": "USD"},
        effective_period=EffectivePeriod(start=start, end=end),
        metadata=ConventionMetadata(sources=(ConventionSource(provider=provider),)),
    )


def _registry(*specs: ConventionSpec) -> ConventionRegistry:
    reg = ConventionRegistry()
    for s in specs:
        reg.register(s)
    return reg


def test_import_register_resolve_and_override_pipeline() -> None:
    # 1. Import -> register -> resolve
    spec = _make_spec("CUSTOM.GAS.SETTLEMENT", params={"payment_lag_days": 5, "product": "TTF"})
    payload = to_json(serialise_convention(spec))
    imported = deserialise_convention(from_json(payload))

    registry = _registry(imported)
    ctx = ResolutionContext(product="TTF", effective_date=date(2027, 1, 15))
    resolved = resolve_settlement(registry, ctx)
    assert resolved.convention_id == "CUSTOM.GAS.SETTLEMENT"
    assert resolved.resolved_convention.parameters["payment_lag_days"] == 5

    # 2. Import -> override -> resolve without mutating original
    ovr = create_override(
        override_id="OVR-LAG-10",
        target_convention_id="CUSTOM.GAS.SETTLEMENT",
        scope=ConventionScope.CONTRACT,
        operation=OverrideOperation.REPLACE,
        field_path=("parameters", "payment_lag_days"),
        value=10,
        reason="Bilateral 10-day settlement lag",
    )
    override_result = apply_override(resolved.resolved_convention, ovr)
    assert override_result.resolved_convention.parameters["payment_lag_days"] == 10
    assert resolved.resolved_convention.parameters["payment_lag_days"] == 5
    assert registry.get("CUSTOM.GAS.SETTLEMENT").parameters["payment_lag_days"] == 5

    # 5. Resolve -> serialise -> deserialise yields equivalent resolved specification
    round_tripped = deserialise_convention(
        from_json(to_json(serialise_convention(override_result.resolved_convention)))
    )
    assert round_tripped == override_result.resolved_convention

    # 8. Invalid override -> validation atomic rejection
    protected_ovr = create_override(
        override_id="OVR-BAD",
        target_convention_id="CUSTOM.GAS.SETTLEMENT",
        scope=ConventionScope.CONTRACT,
        operation=OverrideOperation.REPLACE,
        field_path=("convention_id",),
        value="HIJACKED.ID",
    )
    with pytest.raises(OverrideNotPermittedError):
        apply_override(
            resolved.resolved_convention,
            protected_ovr,
            policy=OverridePolicyConfig(policy=OverrideControlPolicy.STRICT),
        )
    assert resolved.resolved_convention.convention_id == "CUSTOM.GAS.SETTLEMENT"


def test_version_update_historical_query_and_snapshot_reproducibility() -> None:
    store = VersionStore(
        registry_version="2027.1",
        calendar_references={"ICE_ENERGY": "2027.1"},
        units_references={"commodex.units": "1.0.0"},
    )
    v1 = _make_spec(
        "CUSTOM.BRENT.DC",
        family=ConventionFamily.DAY_COUNT,
        version="1.0.0",
        params={"product": "BRENT", "denominator": 360},
        start=date(2027, 1, 1),
    )
    v2 = _make_spec(
        "CUSTOM.BRENT.DC",
        family=ConventionFamily.DAY_COUNT,
        version="2.0.0",
        params={"product": "BRENT", "denominator": 365},
        start=date(2027, 4, 1),
    )

    register_version(
        store,
        v1,
        published_at=datetime(2027, 1, 5, tzinfo=UTC),
        recorded_at=datetime(2027, 1, 5, tzinfo=UTC),
    )
    supersede_version(
        store,
        "1.0.0",
        v2,
        published_at=datetime(2027, 3, 15, tzinfo=UTC),
        recorded_at=datetime(2027, 3, 15, tzinfo=UTC),
    )

    # 3. Version update -> resolve correct effective version
    eff_apr = get_effective_version(store, "CUSTOM.BRENT.DC", date(2027, 4, 10))
    assert eff_apr.meta.version == "2.0.0"

    # 4. Historical query -> version selection with no look-ahead bias
    hist_feb = get_version_as_of(store, "CUSTOM.BRENT.DC", date(2027, 4, 10), datetime(2027, 2, 1, tzinfo=UTC))
    assert hist_feb.meta.version == "1.0.0"

    # 6. Snapshot -> restore -> resolve produces identical convention and fingerprint
    snap = create_snapshot(store, snapshot_id="AUDIT-2027-04", snapshot_version="1.0.0")
    restored = restore_snapshot(snap)
    ctx = ResolutionContext(product="BRENT", effective_date=date(2027, 4, 10))
    res_orig = resolve_day_count(_registry(eff_apr.spec), ctx)
    res_rest = resolve_day_count(_registry(get_effective_version(restored, "CUSTOM.BRENT.DC", date(2027, 4, 10)).spec), ctx)
    assert res_rest.resolved_convention == res_orig.resolved_convention
    assert res_rest.fingerprint == res_orig.fingerprint


def test_provider_conflict_cache_invalidation_concurrent_overrides_deps_and_custom_provider() -> None:
    # 7. Conflicting providers -> resolution structured ambiguity error
    a = _make_spec("CUSTOM.GAS.P1", params={"product": "TTF", "payment_lag_days": 5}, provider="provider_a")
    b = _make_spec("CUSTOM.GAS.P2", params={"product": "TTF", "payment_lag_days": 7}, provider="provider_b")
    conflict_reg = _registry(a, b)
    with pytest.raises(AmbiguousConventionError):
        resolve_settlement(
            conflict_reg,
            ResolutionContext(product="TTF", effective_date=date(2027, 1, 1)),
            config=ResolutionConfig(policy=ResolutionPolicyMode.STRICT),
        )

    # 9. Registry amendment -> cached resolution cache invalidation
    cache = ResolutionCache()
    store = VersionStore()
    store.add_invalidation_hook(cache.invalidate)
    reg = _registry(a)
    ctx = ResolutionContext(product="TTF", effective_date=date(2027, 1, 1))
    first = resolve_settlement(reg, ctx, cache=cache)
    assert len(cache) == 1
    register_version(store, a)  # triggers invalidation hook
    assert len(cache) == 0
    second = resolve_settlement(reg, ctx, cache=cache)
    assert second.fingerprint == first.fingerprint

    # 10. Concurrent temporary overrides -> no cross-context contamination
    barrier = threading.Barrier(2)

    def _run_with_temp(lag_value: int) -> int:
        ovr = create_override(
            override_id=f"TEMP-{lag_value}",
            target_convention_id="CUSTOM.GAS.P1",
            scope=ConventionScope.CONTRACT,
            operation=OverrideOperation.REPLACE,
            field_path=("parameters", "payment_lag_days"),
            value=lag_value,
        )
        with temporary_override(ovr) as active_set:
            barrier.wait(timeout=5.0)
            assert len(active_set) == 1
            res = apply_override(a, active_set[0])
            return int(res.resolved_convention.parameters["payment_lag_days"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_with_temp, 12)
        f2 = pool.submit(_run_with_temp, 20)
        assert (f1.result(), f2.result()) == (12, 20)

    # 11. Missing Calendar dependency -> explicit ConventionDependencyError
    cal_err = UnknownCalendarError("Calendar MISSING_CAL not registered", calendar_id="MISSING_CAL")
    dep_err = wrap_dependency_error(cal_err, convention_id="CUSTOM.GAS.P1", family=ConventionFamily.SETTLEMENT)
    assert isinstance(dep_err, ConventionDependencyError)
    assert dep_err.__cause__ is cal_err
    assert dep_err.context["calendar_id"] == "MISSING_CAL"

    # 12. Incompatible Units reference -> explicit dimensional validation error
    bad_units_spec = _make_spec(
        "CUSTOM.BAD.UNITS",
        family=ConventionFamily.PRICING,
        params={"price_unit": "USD/kg", "settlement_quantity_unit": "m3"},
    )
    with pytest.raises(ConventionValidationError) as exc_info:
        validate_convention(bad_units_spec)
    assert exc_info.value.category == "dimensional"

    # 13. Custom external provider -> full pipeline without modifying Commodex
    external_specs = {
        "EXT.CUSTOM.SWAP": _make_spec(
            "EXT.CUSTOM.SWAP",
            family=ConventionFamily.SETTLEMENT,
            params={"product": "CUSTOM_SWAP", "payment_lag_days": 3},
            provider="internal_db",
        )
    }
    provider = CustomConventionProvider(
        provider_id="internal_db",
        list_fn=lambda family=None: list(external_specs.values()),
    )
    ext_reg = ConventionRegistry()
    ext_reg.register_provider(provider)
    ext_res = resolve_settlement(
        ext_reg,
        ResolutionContext(product="CUSTOM_SWAP", effective_date=date(2027, 2, 1)),
    )
    assert ext_res.convention_id == "EXT.CUSTOM.SWAP"
    assert ext_res.resolved_convention.parameters["payment_lag_days"] == 3

    # Verify JSON adapter can also ingest exported definitions cleanly
    json_adapter = JsonConventionProvider.from_json_string(
        '[{"convention_id": "EXT.JSON.1", "family": "day_count", "version": "1.0.0", "parameters": {"denominator": 360}}]'
    )
    assert json_adapter.get_convention("EXT.JSON.1").parameters["denominator"] == 360
