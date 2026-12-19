"""Tests for commodex.instruments.base.context (Sections 8.1 & 8.2)."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
import inspect

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.instruments.base import context as ctx_mod
from commodex.instruments.base import types as types_mod
from commodex.instruments.base.context import (
    CalendarResolverProtocol,
    ConventionResolverProtocol,
    InstrumentConstructionContext,
    InstrumentContext,
    InstrumentExposureContext,
    InstrumentHistoricalContext,
    InstrumentObservationContext,
    InstrumentQuantityContext,
    InstrumentResolutionContext,
    InstrumentResolverProtocol,
    InstrumentScenarioContext,
    InstrumentValidationContext,
    ObservationProviderProtocol,
    SimulationInput,
    SpecificationResolverProtocol,
)
from commodex.instruments.base.enums import ReferencePolicy, ValidationMode
from commodex.instruments.specifications.types import SpecificationReference


class _StubResolver:
    def resolve(self, *args, **kwargs):
        return {"args": args, "kwargs": kwargs}


class _StubObsProvider:
    def get_observation(self, reference_id: str, *, observation_date=None, as_of=None):
        return {"reference_id": reference_id, "observation_date": observation_date, "as_of": as_of}


def test_section_8_1_all_eight_contexts_and_protocol_injection() -> None:
    # Shared identity with types.py (zero duplication)
    assert InstrumentContext is types_mod.InstrumentContext
    assert InstrumentResolutionContext is types_mod.InstrumentResolutionContext
    assert InstrumentConstructionContext is types_mod.InstrumentConstructionContext
    assert InstrumentValidationContext is types_mod.InstrumentValidationContext

    stub = _StubResolver()
    obs_prov = _StubObsProvider()
    assert isinstance(stub, SpecificationResolverProtocol)
    assert isinstance(stub, CalendarResolverProtocol)
    assert isinstance(stub, ConventionResolverProtocol)
    assert isinstance(stub, InstrumentResolverProtocol)
    assert isinstance(obs_prov, ObservationProviderProtocol)

    as_of = UTCTimestamp(datetime(2027, 3, 15, 16, 0, tzinfo=timezone.utc))

    # 1. Construction context
    c_ctx = InstrumentConstructionContext(
        effective_date=date(2027, 3, 15),
        as_of=as_of,
        specification_reference=SpecificationReference("SPEC.CRUDE", "1.0.0"),
        pinned_versions={"specification": "1.0.0", "calendar": "2027.1"},
        reference_policy=ReferencePolicy.PINNED,
        specification_resolver=stub,
    )
    assert c_ctx.get_pinned_version("calendar") == "2027.1"
    assert c_ctx.reference_policy is ReferencePolicy.PINNED

    # 2. Resolution context with injected resolvers
    r_ctx = InstrumentResolutionContext(
        effective_date=date(2027, 3, 15),
        as_of=as_of,
        specification_resolver=stub,
        calendar_resolver=stub,
        convention_resolver=stub,
        instrument_resolver=stub,
    )
    assert r_ctx.has_core_resolvers is True
    r_ctx.require_core_resolvers()

    # Missing core resolver raises clearly when required
    incomplete_r_ctx = InstrumentResolutionContext(effective_date=date(2027, 3, 15))
    assert incomplete_r_ctx.has_core_resolvers is False
    with pytest.raises(ValueError, match="specification_resolver"):
        incomplete_r_ctx.require_core_resolvers()

    # Non-conforming resolver rejected at construction
    with pytest.raises(TypeError, match="SpecificationResolverProtocol"):
        InstrumentResolutionContext(specification_resolver=object())  # type: ignore[arg-type]

    # 3. Validation context
    v_ctx = InstrumentValidationContext(
        effective_date=date(2027, 3, 15),
        mode=ValidationMode.CONTEXTUAL,
        require_settlement_definition=True,
        convention_resolver=stub,
    )
    assert v_ctx.mode is ValidationMode.CONTEXTUAL

    # 4. Quantity context
    q_ctx = InstrumentQuantityContext(
        effective_date=date(2027, 3, 15),
        delivery_period_start=date(2027, 4, 1),
        delivery_period_end=date(2027, 4, 30),
        nominated_quantity=Decimal("1000"),
        calendar_resolver=stub,
    )
    assert q_ctx.nominated_quantity == Decimal("1000")

    # 5. Exposure context with exact Decimal/Fraction FX rates
    e_ctx = InstrumentExposureContext(
        effective_date=date(2027, 3, 15),
        base_currency="eur",
        target_unit="MWh",
        quantity_context=q_ctx,
        fx_rates={"eur/usd": Fraction(108, 100)},
    )
    assert e_ctx.base_currency == "EUR"
    assert e_ctx.fx_rates["EUR/USD"] == Fraction(108, 100)
    with pytest.raises(TypeError, match="not float"):
        InstrumentExposureContext(fx_rates={"EUR/USD": 1.08})  # type: ignore[dict-item]

    # 6. Observation context
    o_ctx = InstrumentObservationContext(
        observation_start=date(2027, 3, 1),
        observation_end=date(2027, 3, 31),
        observation_provider=obs_prov,
        supplied_observations={"BENCH.WTI": Decimal("78.50")},
    )
    assert o_ctx.supplied_observations["BENCH.WTI"] == Decimal("78.50")

    # 7. Historical context (requires explicit effective_date AND knowledge timestamp as_of)
    h_ctx = InstrumentHistoricalContext(
        effective_date=date(2026, 6, 1),
        as_of=UTCTimestamp(datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc)),
        specification_resolver=stub,
        calendar_resolver=stub,
        convention_resolver=stub,
        pinned_versions={"specification": "0.9.0"},
    )
    assert h_ctx.is_known_at_cutoff(
        published_at=datetime(2026, 6, 1, 17, 0, tzinfo=timezone.utc)
    ) is True
    assert h_ctx.is_known_at_cutoff(
        recorded_at=datetime(2026, 6, 2, 8, 0, tzinfo=timezone.utc)
    ) is False
    projected = h_ctx.to_resolution_context()
    assert projected.as_of == h_ctx.as_of
    assert projected.get_pinned_version("specification") == "0.9.0"

    # 8. Scenario context (strictly hypothetical)
    s_ctx = InstrumentScenarioContext(
        scenario_id="STRESS.VOL.UP",
        base_context=r_ctx,
        term_overrides={"currency": "EUR"},
        simulation_inputs=(SimulationInput(name="vol_bump", value=0.10),),
        description="Parallel volatility stress",
    )
    assert s_ctx.is_hypothetical is True
    with pytest.raises(ValueError, match="hypothetical"):
        InstrumentScenarioContext(scenario_id="BAD", is_hypothetical=False)


def test_section_8_2_offline_immutability_and_no_system_clock_usage() -> None:
    # Historical context rejects missing time inputs
    with pytest.raises(ValueError, match="effective_date"):
        InstrumentHistoricalContext(as_of=UTCTimestamp(datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)))
    with pytest.raises(ValueError, match="knowledge timestamp"):
        InstrumentHistoricalContext(effective_date=date(2026, 6, 1))
    with pytest.raises(ValueError, match="knowledge timestamp"):
        InstrumentHistoricalContext(effective_date=date(2026, 6, 1), as_of=None)  # type: ignore[arg-type]

    # Immutable context & frozen nested mappings
    ctx = InstrumentContext(pinned_versions={"cal": "1.0"}, parameters={"a": {"b": 1}})
    with pytest.raises(FrozenInstanceError):
        ctx.currency = "USD"  # type: ignore[misc]
    with pytest.raises(TypeError):
        ctx.pinned_versions["cal"] = "2.0"  # type: ignore[index]
    with pytest.raises(TypeError):
        ctx.parameters["a"]["b"] = 2  # type: ignore[index]

    # AST verification: context.py must NEVER call datetime.now(), date.today(), or utcnow()
    tree = ast.parse(inspect.getsource(ctx_mod))
    clock_calls = [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"now", "today", "utcnow"}
    ]
    assert clock_calls == []
