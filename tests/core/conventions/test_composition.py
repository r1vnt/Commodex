"""Tests for commodex.core.conventions.composition (layered INHERITED composition)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from commodex.core.conventions import (
    ConventionContext,
    ConventionFamily,
    ConventionMetadata,
    ConventionRegistry,
    ConventionSource,
    ConventionSpec,
    EffectivePeriod,
)
from commodex.core.conventions.composition import (
    ComposedConvention,
    CompositionConflictError,
    CompositionLayer,
    ConventionCompositionError,
    MergeStrategy,
    compose_family,
    compose_layers,
    explain_composition,
)
from commodex.core.conventions.exceptions import (
    ConflictingConventionError,
    ConventionNotFoundError,
)
from commodex.core.conventions.resolution import ResolutionContext, ResolutionLevel

PAY = ConventionFamily.PAYMENT


def _spec(cid, params, *, family=PAY, version="1", period=EffectivePeriod(), **kw):
    return ConventionSpec(
        convention_id=cid, family=family, version=version,
        parameters=params, effective_period=period, **kw,
    )


GLOBAL = _spec("PAY.GLOBAL", {"currency": "USD", "lag": {"days": 30, "unit": "calendar"}, "netting": True})
EXCHANGE = _spec("PAY.ICE", {"exchange": "ICE", "lag": {"days": 5}})
CONTRACT = _spec("PAY.BRENT.C1", {"contract_id": "C1", "currency": "EUR"})


def test_narrower_layers_inherit_and_replace_with_provenance():
    composed = compose_layers([CONTRACT, GLOBAL, EXCHANGE])  # argument order is irrelevant

    assert composed.levels == (ResolutionLevel.GLOBAL, ResolutionLevel.EXCHANGE, ResolutionLevel.CONTRACT)
    params = composed.parameters
    assert params["currency"] == "EUR"
    assert params["lag"] == {"days": 5, "unit": "calendar"}  # deep merge keeps inherited unit
    assert params["netting"] is True

    assert composed.source_of("currency").level is ResolutionLevel.CONTRACT
    assert composed.source_of("currency").overridden == (ResolutionLevel.GLOBAL,)
    assert composed.source_of("lag.days").convention_id == "PAY.ICE"
    assert composed.source_of("lag.unit").level is ResolutionLevel.GLOBAL
    assert composed.source_of("lag").level is ResolutionLevel.EXCHANGE  # narrowest contributor
    assert composed.contributed_by("global") == (("lag", "unit"), ("netting",))

    assert composed.spec.convention_id == "PAY.BRENT.C1"
    assert composed.spec.family is PAY
    assert not composed.conflicts and composed.fingerprint.startswith("sha256:")
    with pytest.raises(KeyError):
        composed.source_of("missing")


def test_inputs_are_not_mutated_and_fingerprint_is_deterministic():
    before = dict(GLOBAL.parameters)
    a = compose_layers([GLOBAL, EXCHANGE, CONTRACT])
    b = compose_layers([CONTRACT, EXCHANGE, GLOBAL])
    assert dict(GLOBAL.parameters) == before
    assert a.fingerprint == b.fingerprint
    assert compose_layers([GLOBAL, EXCHANGE]).fingerprint != a.fingerprint


def test_replace_strategy_swaps_whole_top_level_values():
    composed = compose_layers([GLOBAL, EXCHANGE], strategy="replace")
    assert composed.strategy is MergeStrategy.REPLACE
    assert composed.parameters["lag"] == {"days": 5}
    assert composed.source_of("lag").level is ResolutionLevel.EXCHANGE


def test_mandatory_layer_locks_its_values():
    locked_global = _spec("PAY.REG", {"scope": "jurisdiction", "currency": "USD", "mandatory": True})
    with pytest.raises(CompositionConflictError) as info:
        compose_layers([locked_global, CONTRACT])
    err = info.value
    assert isinstance(err, ConflictingConventionError) and isinstance(err, ValueError)
    assert err.field == "currency"

    # Restating the same value is not a conflict.
    same = _spec("PAY.C2", {"contract_id": "C2", "currency": "USD"})
    assert compose_layers([locked_global, same]).parameters["currency"] == "USD"


def test_explicit_locks_and_non_strict_mode():
    layer = CompositionLayer(GLOBAL, locked={"lag.days"})
    with pytest.raises(CompositionConflictError):
        compose_layers([layer, EXCHANGE])

    composed = compose_layers([layer, EXCHANGE], strict=False)
    assert composed.parameters["lag"]["days"] == 5
    (conflict,) = composed.conflicts
    assert conflict.category == "locked" and conflict.path == ("lag", "days")
    assert conflict.broader_level is ResolutionLevel.GLOBAL
    assert "narrower value applied" in composed.warnings[0]

    with pytest.raises(TypeError):
        CompositionLayer(GLOBAL, locked="currency")


def test_shape_conflicts_under_deep_merge():
    scalar_lag = _spec("PAY.C3", {"contract_id": "C3", "lag": 2})
    with pytest.raises(CompositionConflictError):
        compose_layers([GLOBAL, scalar_lag])
    composed = compose_layers([GLOBAL, scalar_lag], strict=False)
    assert composed.parameters["lag"] == 2
    assert composed.conflicts[0].category == "shape"
    assert composed.source_of("lag").level is ResolutionLevel.CONTRACT
    # REPLACE treats it as a normal replacement.
    assert compose_layers([GLOBAL, scalar_lag], strategy="replace").parameters["lag"] == 2


def test_structural_errors():
    with pytest.raises(ConventionCompositionError):
        compose_layers([])
    with pytest.raises(ConventionCompositionError, match="one family"):
        compose_layers([GLOBAL, _spec("SET.X", {}, family=ConventionFamily.SETTLEMENT)])
    with pytest.raises(ConventionCompositionError, match="one per level"):
        compose_layers([GLOBAL, _spec("PAY.GLOBAL2", {"currency": "GBP"})])
    with pytest.raises(ConventionCompositionError, match="do not overlap"):
        compose_layers([
            _spec("PAY.OLD", {}, period=EffectivePeriod(date(2020, 1, 1), date(2021, 1, 1))),
            _spec("PAY.NEW", {"exchange": "ICE"}, period=EffectivePeriod(date(2022, 1, 1))),
        ])


def test_spec_attributes_are_combined_across_layers():
    src_a, src_b = ConventionSource("ISDA"), ConventionSource("ICE")
    a = _spec(
        "PAY.A", {"currency": "USD"},
        period=EffectivePeriod(date(2020, 1, 1), date(2030, 1, 1)),
        published_at=datetime(2020, 1, 1, tzinfo=UTC),
        required_context=frozenset({"currency"}),
        metadata=ConventionMetadata("global rule", (src_a,)),
    )
    b = _spec(
        "PAY.B", {"exchange": "ICE"},
        period=EffectivePeriod(date(2024, 1, 1)),
        published_at=datetime(2024, 6, 1, tzinfo=UTC),
        required_context=frozenset({"exchange_id"}),
        metadata=ConventionMetadata("", (src_b, src_a)),
    )
    spec = compose_layers([a, b], convention_id="PAY.EFFECTIVE", version="2").spec
    assert (spec.convention_id, spec.version) == ("PAY.EFFECTIVE", "2")
    assert spec.effective_period == EffectivePeriod(date(2024, 1, 1), date(2030, 1, 1))
    assert spec.published_at == datetime(2024, 6, 1, tzinfo=UTC)
    assert spec.required_context == {"currency", "exchange_id"}
    assert spec.metadata.description == "global rule"
    assert spec.metadata.sources == (src_a, src_b)


def test_context_effectivity_is_enforced():
    dated = _spec("PAY.D", {"exchange": "ICE"}, period=EffectivePeriod(date(2025, 1, 1)))
    ok = compose_layers([GLOBAL, dated], context=ConventionContext(effective_date=date(2025, 6, 1)))
    assert ok.parameters["exchange"] == "ICE"
    with pytest.raises(ConventionCompositionError, match="not effective"):
        compose_layers([GLOBAL, dated], context=ConventionContext(effective_date=date(2024, 6, 1)))


def test_compose_family_from_registry():
    reg = ConventionRegistry()
    for spec in (GLOBAL, EXCHANGE, CONTRACT, _spec("PAY.CME", {"exchange": "CME", "lag": {"days": 2}})):
        reg.register(spec)

    composed = compose_family(
        reg, PAY, ResolutionContext(exchange="ICE", contract_id="C1"),
        config=None,
    )
    assert isinstance(composed, ComposedConvention)
    assert composed.parameters["lag"] == {"days": 5, "unit": "calendar"}
    assert composed.parameters["currency"] == "EUR"
    assert "PAY.CME" not in {str(lay.spec.convention_id) for lay in composed.layers}

    with pytest.raises(ConventionNotFoundError):
        compose_family(reg, ConventionFamily.SETTLEMENT)


def test_explain_composition_report():
    report = explain_composition(compose_layers([GLOBAL, EXCHANGE, CONTRACT]))
    assert "Composed payment convention PAY.BRENT.C1@1" in report
    assert "currency = 'EUR'  <- contract PAY.BRENT.C1 (replaces global)" in report
    assert "lag.unit = 'calendar'  <- global PAY.GLOBAL" in report
    with pytest.raises(TypeError):
        explain_composition(object())  # type: ignore[arg-type]
