"""Structural contracts for first-party and third-party instrument definitions."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.base import context, protocols as p
from commodex.instruments.base.base import BaseInstrument
from commodex.instruments.base.dependencies import resolve_dependencies
from commodex.instruments.base.enums import InstrumentType
from commodex.instruments.base.exposure import get_contractual_exposure
from commodex.instruments.base.types import (
    InstrumentId, InstrumentNotional, InstrumentTerms, InstrumentVersion, UnderlyingReference,
)


@dataclass(frozen=True)
class External:
    instrument_id: InstrumentId
    instrument_type: InstrumentType = InstrumentType.SPOT
    version: InstrumentVersion = InstrumentVersion("1")

    def get_terms(self) -> InstrumentTerms:
        return InstrumentTerms()

    def get_linear_multiplier(self) -> Decimal:
        return Decimal("25")


class Provider:
    provider_id = "EXTERNAL"

    def __init__(self):
        self.calls = []

    def get_instrument(
        self, instrument_id: InstrumentId, *, context: context.InstrumentResolutionContext | None = None,
    ) -> External:
        self.calls.append((instrument_id, context))
        return External(instrument_id)


def instrument():
    return BaseInstrument(
        instrument_id="ROOT", instrument_type="forward", version="1",
        specification_reference={"specification_id": "SPEC", "version": "1"},
        terms=InstrumentTerms(notional_definition=InstrumentNotional(amount=10, currency="USD")),
        underlying_references=(UnderlyingReference(reference_id="SPOT", instrument_id="SPOT"),),
    )


def test_external_interfaces_are_independent():
    provider: p.InstrumentProviderProtocol = Provider()
    item: p.InstrumentProtocol = provider.get_instrument(InstrumentId("SPOT"))
    assert isinstance(provider, p.InstrumentProviderProtocol)
    assert isinstance(item, p.InstrumentProtocol)
    assert isinstance(item, p.IdentifiableInstrument)
    assert isinstance(item, p.VersionedInstrument)
    assert isinstance(item, p.LinearInstrumentProtocol)
    assert not isinstance(item, p.NonLinearInstrumentProtocol)
    assert not isinstance(item, p.DeliverableInstrumentProtocol)
    assert not isinstance(item, p.SerialisableInstrument)
    assert not isinstance(item, BaseInstrument)
    assert not isinstance(provider, p.InstrumentResolverProtocol)
    assert p.InstrumentResolverProtocol is context.InstrumentResolverProtocol


def test_builtin_interfaces():
    item = instrument()
    for protocol in (
        p.InstrumentProtocol, p.ValidatableInstrument, p.DependencyAwareInstrument,
        p.UnderlyingAwareInstrument, p.QuantityAwareInstrument, p.NotionalAwareInstrument,
        p.ExposureAwareInstrument, p.LifecycleAwareInstrument, p.SettlementAwareInstrument,
        p.ObservableInstrument, p.PayoffAwareInstrument, p.CashFlowAwareInstrument,
        p.SerialisableInstrument,
    ):
        assert isinstance(item, protocol)
    assert item.get_notional_definition() == item.terms.notional_definition
    assert item.get_contractual_exposure() == get_contractual_exposure(item)
    assert not isinstance(item, p.ComposableInstrument)


@pytest.mark.parametrize("historical", [False, True])
def test_provider_context(historical):
    provider = Provider()
    dates = dict(effective_date=date(2027, 3, 1), as_of=datetime(2027, 3, 10, tzinfo=timezone.utc))
    cls = context.InstrumentHistoricalContext if historical else context.InstrumentResolutionContext
    ctx = cls(**dates, market_id="M")
    report = resolve_dependencies(instrument(), providers={"instrument": provider}, context=ctx)
    assert any(isinstance(r.resolved_object, External) for r in report.resolved)
    assert provider.calls
    for key, received in provider.calls:
        assert isinstance(key, InstrumentId) and key == "SPOT"
        assert isinstance(received, context.InstrumentResolutionContext)
        assert (received.as_of, received.effective_date, received.market_id) == (ctx.as_of, ctx.effective_date, "M")
        if not historical:
            assert received is ctx


def test_public_protocols_are_runtime_checkable():
    assert len(set(p.__all__)) == 42  # 41 + the shared ElectionProvider
    for name in p.__all__:
        assert not isinstance(object(), getattr(p, name))
