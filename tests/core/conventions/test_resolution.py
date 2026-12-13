"""Comprehensive tests for commodex.core.conventions.resolution (Sections 2.1-2.6)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from commodex.core.conventions import (
    ConventionFamily,
    ConventionOverride,
    ConventionReference,
    ConventionRegistry,
    ConventionScope,
    ConventionSpec,
    EffectivePeriod,
    MarketConventionProfile,
    resolution,
)
from commodex.core.conventions.adapters import MemoryConventionProvider
from commodex.core.conventions.resolution import (
    AmbiguousResolutionError,
    ConventionCompatibilityError,
    ConventionNotFoundError,
    ConventionResolution,
    FamilyPrecedenceRule,
    MandatoryConventionError,
    ReferenceCycleError,
    ResolutionCache,
    ResolutionConfig,
    ResolutionContext,
    ResolutionLevel,
    ResolutionPolicyMode,
    check_compatibility,
    explain_resolution,
    resolve,
    resolve_alias,
    resolve_benchmark,
    resolve_collateral,
    resolve_contract,
    resolve_day_count,
    resolve_delivery,
    resolve_family,
    resolve_many,
    resolve_payment,
    resolve_pricing,
    resolve_profile,
    resolve_quality,
    resolve_quantity,
    resolve_quotation,
    resolve_reference,
    resolve_settlement,
    resolve_trade,
    resolve_version,
    trace_resolution,
)


def _spec(
    cid: str,
    family: ConventionFamily,
    version: str = "1",
    *,
    params: dict[str, object] | None = None,
    start: date | None = None,
    end: date | None = None,
    published_at: datetime | None = None,
) -> ConventionSpec:
    return ConventionSpec(
        convention_id=cid,
        family=family,
        version=version,
        parameters=params or {},
        effective_period=EffectivePeriod(start=start, end=end),
        published_at=published_at,
    )


def test_resolution_hierarchy_and_registration_order_determinism():
    specs = [
        _spec("GLOBAL.PAY", ConventionFamily.PAYMENT, params={"scope": "global", "lag_days": 30}),
        _spec("JURIS.PAY", ConventionFamily.PAYMENT, params={"jurisdiction": "US", "lag_days": 20}),
        _spec("COMM.PAY", ConventionFamily.PAYMENT, params={"commodity": "NATURAL_GAS", "lag_days": 15}),
        _spec("EXCH.PAY", ConventionFamily.PAYMENT, params={"exchange": "CME", "lag_days": 5}),
        _spec("PROD.PAY", ConventionFamily.PAYMENT, params={"product": "NG_FUT", "lag_days": 2}),
        _spec("CONTRACT.PAY", ConventionFamily.PAYMENT, params={"contract_id": "C-100", "lag_days": 1}),
    ]

    # Register in forward vs reversed order -> identical deterministic winner!
    reg_fwd = ConventionRegistry()
    reg_rev = ConventionRegistry()
    for s in specs:
        reg_fwd.register(s)
    for s in reversed(specs):
        reg_rev.register(s)

    ctx = ResolutionContext(
        jurisdiction="US",
        commodity="NATURAL_GAS",
        exchange="CME",
        product="NG_FUT",
        contract_id="C-100",
    )
    res_fwd = resolve_payment(reg_fwd, ctx)
    res_rev = resolve_payment(reg_rev, ctx)
    assert isinstance(res_fwd, ConventionResolution)
    assert res_fwd.convention_id == "CONTRACT.PAY"
    assert res_fwd.matched_scope is ConventionScope.CONTRACT
    assert res_fwd.fingerprint == res_rev.fingerprint

    # Explicit transaction override takes highest precedence (level 1)
    ov = ConventionOverride(
        target=ConventionReference("CONTRACT.PAY", "1"),
        changes={"lag_days": 0},
        reason="Same-day cash settlement agreed",
    )
    res_ov = resolve_payment(reg_fwd, ResolutionContext(contract_id="C-100", overrides=(ov,)))
    assert res_ov.parameters["lag_days"] == 0
    assert res_ov.applied_overrides == (ov,)

    # Permissive fallback to GLOBAL emits an auditable warning
    res_global = resolve_payment(
        reg_fwd,
        ResolutionContext(commodity="UNMATCHED_COMMODITY"),
        config=ResolutionConfig(policy=ResolutionPolicyMode.PERMISSIVE),
    )
    assert res_global.convention_id == "GLOBAL.PAY"
    assert res_global.matched_scope is ConventionScope.GLOBAL
    assert len(res_global.warnings) == 1

    # Strict mode rejects global fallback when allow_global_default=False
    with pytest.raises(ConventionNotFoundError):
        resolve_payment(
            reg_fwd,
            ResolutionContext(commodity="UNMATCHED_COMMODITY"),
            config=ResolutionConfig(policy=ResolutionPolicyMode.STRICT),
        )


def test_mandatory_exchange_convention_cannot_be_overridden_by_bilateral():
    reg = ConventionRegistry()
    reg.register(
        _spec(
            "CME.MANDATORY.SETTLE",
            ConventionFamily.SETTLEMENT,
            params={"exchange": "CME", "method": "cash", "mandatory": True},
        )
    )
    reg.register(
        _spec(
            "BILATERAL.CONTRACT.SETTLE",
            ConventionFamily.SETTLEMENT,
            params={"contract_id": "C-99", "method": "physical"},
        )
    )
    cfg = ResolutionConfig(
        family_rules={
            ConventionFamily.SETTLEMENT: FamilyPrecedenceRule(
                family=ConventionFamily.SETTLEMENT,
                mandatory_scopes=frozenset({ResolutionLevel.EXCHANGE}),
                allow_override_of_mandatory=False,
            )
        }
    )
    ctx = ResolutionContext(exchange="CME", contract_id="C-99")
    with pytest.raises(MandatoryConventionError):
        resolve_settlement(reg, ctx, config=cfg)

    # Also cannot apply an explicit override onto a mandatory convention
    ov = ConventionOverride(
        target=ConventionReference("CME.MANDATORY.SETTLE", "1"),
        changes={"method": "physical"},
        reason="Attempted bypass",
    )
    with pytest.raises(MandatoryConventionError):
        resolve_settlement(
            reg,
            ResolutionContext(exchange="CME", overrides=(ov,)),
            config=cfg,
        )


def test_effective_date_knowledge_time_version_pinning_and_provider_priority():
    reg = ConventionRegistry()
    prov_vendor = MemoryConventionProvider(
        [
            _spec(
                "OIL.BENCH",
                ConventionFamily.BENCHMARK,
                version="1.0.0",
                params={"commodity": "CRUDE_OIL", "series": "V1"},
                start=date(2020, 1, 1),
                end=date(2025, 12, 31),
                published_at=datetime(2020, 1, 1, 0, 0, tzinfo=UTC),
            ),
            _spec(
                "OIL.BENCH",
                ConventionFamily.BENCHMARK,
                version="2.0.0",
                params={"commodity": "CRUDE_OIL", "series": "V2"},
                start=date(2026, 1, 1),
                end=None,
                published_at=datetime(2026, 3, 1, 0, 0, tzinfo=UTC),
            ),
        ],
        provider_id="vendor_a",
    )
    prov_internal = MemoryConventionProvider(
        [
            _spec(
                "OIL.BENCH.INTERNAL",
                ConventionFamily.BENCHMARK,
                version="1.0.0",
                params={"commodity": "CRUDE_OIL", "series": "INT", "source_type": "user_defined"},
                start=date(2020, 1, 1),
                end=None,
                published_at=datetime(2020, 1, 1, 0, 0, tzinfo=UTC),
            )
        ],
        provider_id="internal_desk",
    )
    reg.register_provider(prov_vendor)
    reg.register_provider(prov_internal)

    # Point-in-time filtering excludes v2.0.0 when as_of is before 2026-03-01 (and v1 ended 2025-12-31)
    with pytest.raises(ConventionNotFoundError):
        resolve_benchmark(
            reg,
            ResolutionContext(
                commodity="CRUDE_OIL",
                effective_date=date(2026, 2, 15),
                as_of=datetime(2026, 2, 1, 0, 0, tzinfo=UTC),
                provider_id="vendor_a",
            ),
            config=ResolutionConfig(require_point_in_time=True),
        )

    # For 2024-06-01 under vendor_a, v1.0.0 is selected; under USER_PREFERRED, internal user-defined wins!
    res_v1 = resolve_benchmark(
        reg,
        ResolutionContext(
            commodity="CRUDE_OIL",
            effective_date=date(2024, 6, 1),
            as_of=datetime(2025, 1, 1, 0, 0, tzinfo=UTC),
            provider_id="vendor_a",
        ),
        config=ResolutionConfig(require_point_in_time=True),
    )
    assert res_v1.convention_version == "1.0.0"
    assert res_v1.provider_id == "vendor_a"

    res_user = resolve_benchmark(
        reg,
        ResolutionContext(
            commodity="CRUDE_OIL",
            effective_date=date(2024, 6, 1),
            as_of=datetime(2025, 1, 1, 0, 0, tzinfo=UTC),
        ),
        config=ResolutionConfig(
            policy=ResolutionPolicyMode.USER_PREFERRED,
            require_point_in_time=True,
        ),
    )
    assert res_user.convention_id == "OIL.BENCH.INTERNAL"


def test_point_in_time_exclusion_version_constraints_and_ambiguity():
    reg = ConventionRegistry()
    p1 = MemoryConventionProvider(
        [
            _spec(
                "GAS.DC",
                ConventionFamily.DAY_COUNT,
                version="1.0.0",
                params={"commodity": "GAS", "basis": "ACT/360"},
                start=date(2020, 1, 1),
                end=None,
                published_at=datetime(2020, 1, 1, 0, 0, tzinfo=UTC),
            ),
            _spec(
                "GAS.DC",
                ConventionFamily.DAY_COUNT,
                version="2.0.0",
                params={"commodity": "GAS", "basis": "ACT/365F"},
                start=date(2020, 1, 1),
                end=None,
                published_at=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
            ),
        ],
        provider_id="prov_a",
    )
    reg.register_provider(p1)

    # Before v2 publication (as_of=2026-05-01), only v1.0.0 is visible!
    res_before = resolve_day_count(
        reg,
        ResolutionContext(
            commodity="GAS",
            effective_date=date(2026, 5, 1),
            as_of=datetime(2026, 5, 1, 0, 0, tzinfo=UTC),
        ),
        config=ResolutionConfig(policy=ResolutionPolicyMode.POINT_IN_TIME),
    )
    assert res_before.convention_version == "1.0.0"

    # After v2 publication without version constraint -> AmbiguousResolutionError (never silent!)
    with pytest.raises(AmbiguousResolutionError):
        resolve_day_count(
            reg,
            ResolutionContext(
                commodity="GAS",
                effective_date=date(2026, 7, 1),
                as_of=datetime(2026, 7, 1, 0, 0, tzinfo=UTC),
            ),
        )

    # Version constraint resolves cleanly
    spec_v2 = resolve_version(
        reg,
        "GAS.DC",
        version_constraint=">=2.0.0",
        context=ResolutionContext(commodity="GAS", effective_date=date(2026, 7, 1)),
    )
    assert spec_v2.version == "2.0.0"

    # Provider priority breaks ties between two providers
    reg2 = ConventionRegistry()
    reg2.register_provider(
        MemoryConventionProvider(
            [_spec("TIE.A", ConventionFamily.TRADE, params={"commodity": "GOLD"})],
            provider_id="vendor_slow",
        )
    )
    reg2.register_provider(
        MemoryConventionProvider(
            [_spec("TIE.B", ConventionFamily.TRADE, params={"commodity": "GOLD"})],
            provider_id="desk_primary",
        )
    )
    with pytest.raises(AmbiguousResolutionError):
        resolve_trade(reg2, ResolutionContext(commodity="GOLD"))

    res_pref = resolve_trade(
        reg2,
        ResolutionContext(commodity="GOLD"),
        config=ResolutionConfig(preferred_providers=("desk_primary", "vendor_slow")),
    )
    assert res_pref.convention_id == "TIE.B"
    assert res_pref.provider_id == "desk_primary"


def test_atomic_profile_compatibility_cycles_cache_and_all_family_helpers():
    reg = ConventionRegistry()
    # Register one convention for every family + a reference cycle + an incompatible quantity
    reg.register(_spec("P.DC", ConventionFamily.DAY_COUNT, params={"commodity": "OIL", "basis": "ACT/360"}))
    reg.register(_spec("P.SETTLE", ConventionFamily.SETTLEMENT, params={"commodity": "OIL", "method": "hybrid", "currency": "USD"}))
    reg.register(_spec("P.QUOTE", ConventionFamily.QUOTATION, params={"commodity": "OIL", "price_unit": "USD/bbl"}))
    reg.register(_spec("P.PRICE", ConventionFamily.PRICING, params={"commodity": "OIL", "price_unit": "USD/bbl", "currency": "USD"}))
    reg.register(_spec("P.DELIV", ConventionFamily.DELIVERY, params={"commodity": "OIL", "mechanism": "vessel_loading"}))
    reg.register(_spec("P.QTY.OK", ConventionFamily.QUANTITY, params={"commodity": "OIL", "quantity_unit": "bbl"}))
    reg.register(_spec("P.QTY.BAD", ConventionFamily.QUANTITY, params={"commodity": "OIL", "contract_id": "BAD-C", "quantity_unit": "MWh"}))
    reg.register(_spec("P.QUAL", ConventionFamily.QUALITY, params={"commodity": "OIL"}))
    reg.register(_spec("P.PAY", ConventionFamily.PAYMENT, params={"commodity": "OIL", "currency": "USD"}))
    reg.register(_spec("P.CONTRACT", ConventionFamily.CONTRACT, params={"commodity": "OIL"}))
    reg.register(_spec("P.COLLAT", ConventionFamily.COLLATERAL, params={"commodity": "OIL"}))
    reg.register(_spec("P.TRADE", ConventionFamily.TRADE, params={"commodity": "OIL"}))
    reg.register(_spec("P.BENCH", ConventionFamily.BENCHMARK, params={"commodity": "OIL"}))
    reg.register_alias("OIL_PRICE_ALIAS", "P.PRICE")

    ctx = ResolutionContext(commodity="OIL")
    assert resolve_alias(reg, "OIL_PRICE_ALIAS") == "P.PRICE"
    assert resolve_day_count(reg, ctx).convention_id == "P.DC"
    assert resolve_settlement(reg, ctx).convention_id == "P.SETTLE"
    assert resolve_quotation(reg, ctx).convention_id == "P.QUOTE"
    assert resolve_pricing(reg, ctx).convention_id == "P.PRICE"
    assert resolve_delivery(reg, ctx).convention_id == "P.DELIV"
    assert resolve_quantity(reg, ctx).convention_id == "P.QTY.OK"
    assert resolve_quality(reg, ctx).convention_id == "P.QUAL"
    assert resolve_payment(reg, ctx).convention_id == "P.PAY"
    assert resolve_contract(reg, ctx).convention_id == "P.CONTRACT"
    assert resolve_collateral(reg, ctx).convention_id == "P.COLLAT"
    assert resolve_trade(reg, ctx).convention_id == "P.TRADE"
    assert resolve_benchmark(reg, ctx).convention_id == "P.BENCH"

    # Atomic profile resolution succeeds when pricing (USD/bbl) and quantity (bbl) are compatible
    profile = resolve_profile(
        reg,
        (
            ConventionFamily.PRICING,
            ConventionFamily.QUANTITY,
            ConventionFamily.SETTLEMENT,
            ConventionFamily.PAYMENT,
        ),
        ctx,
        profile_id="OIL.PROFILE",
    )
    assert profile.profile_id == "OIL.PROFILE"
    assert set(profile.conventions.keys()) == {"pricing", "quantity", "settlement", "payment"}

    # Atomic profile rejects dimensionally incompatible USD/bbl + MWh!
    bad_profile = MarketConventionProfile(
        market_id="BAD.PROFILE",
        conventions={
            "pricing": ConventionReference("P.PRICE", "1"),
            "quantity": ConventionReference("P.QTY.BAD", "1"),
        },
    )
    with pytest.raises(ConventionCompatibilityError, match="Incompatible dimensions"):
        resolve_profile(reg, bad_profile, ResolutionContext(commodity="OIL", contract_id="BAD-C"))

    # Reference cycle detection
    reg.register(_spec("CYCLE.A", ConventionFamily.TRADE, params={"refers_to": "CYCLE.B"}))
    reg.register(_spec("CYCLE.B", ConventionFamily.TRADE, params={"refers_to": "CYCLE.A"}))
    with pytest.raises(ReferenceCycleError):
        resolve_reference(reg, "CYCLE.A")

    # Cache hit & automatic invalidation following registry mutation
    cache = ResolutionCache()
    r1 = resolve_pricing(reg, ctx, cache=cache)
    assert len(cache) == 1
    r2 = resolve_pricing(reg, ctx, cache=cache)
    assert r1 == r2
    reg.register(
        _spec(
            "P.PRICE.CONTRACT",
            ConventionFamily.PRICING,
            params={"commodity": "OIL", "contract_id": "C-NEW", "price_unit": "USD/bbl"},
        )
    )
    # Registry mutated -> snapshot changed -> cache invalidates automatically!
    r3 = resolve_pricing(reg, ResolutionContext(commodity="OIL", contract_id="C-NEW"), cache=cache)
    assert r3.convention_id == "P.PRICE.CONTRACT"

    # Explain & trace helpers
    explanation = explain_resolution(reg, family=ConventionFamily.PRICING, context=ctx)
    assert "RESOLVED: P.PRICE@1" in explanation
    trace = trace_resolution(reg, family=ConventionFamily.PRICING, context=ctx)
    assert trace.selected is not None

    # Verify all required Section 2.3 functions exist in resolution.__all__
    required_funcs = (
        "resolve",
        "resolve_many",
        "resolve_family",
        "resolve_profile",
        "resolve_day_count",
        "resolve_settlement",
        "resolve_quotation",
        "resolve_pricing",
        "resolve_delivery",
        "resolve_quantity",
        "resolve_quality",
        "resolve_payment",
        "resolve_contract",
        "resolve_collateral",
        "resolve_trade",
        "resolve_benchmark",
        "resolve_alias",
        "resolve_reference",
        "resolve_version",
        "find_candidates",
        "filter_candidates",
        "rank_candidates",
        "check_applicability",
        "check_compatibility",
        "detect_conflicts",
        "explain_resolution",
        "trace_resolution",
    )
    for fn_name in required_funcs:
        assert fn_name in resolution.__all__
        assert callable(getattr(resolution, fn_name))
