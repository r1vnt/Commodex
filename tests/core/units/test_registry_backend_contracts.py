"""Pint compatibility paths, isolated context redefinition and singleton races."""
import commodex.core.units.registry as _domain_registry
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
import threading
import pint
import pytest
from commodex.core.units import registry as r


def test_decimal_offset_fallback_preserves_alias_identity_and_affine_values(monkeypatch):
    original = r.OffsetConverter.to_reference
    def old_pint_offset(self,value,inplace=False):
        if isinstance(value,D): raise TypeError('simulated older Pint Decimal offset limitation')
        return original(self,value,inplace)
    monkeypatch.setattr(r.OffsetConverter,'to_reference',old_pint_offset)
    isolated = _domain_registry._new_registry()
    assert isolated.Quantity(D(0),'degC').to('K').magnitude == D('273.15')
    assert isolated.Quantity(D('273.15'),'K').to('degC').magnitude == 0
    assert isolated.Quantity(2.,'degC').to('K').magnitude == pytest.approx(275.15)
    definition = isolated._units['degree_Celsius']
    assert isinstance(definition.converter,r._DecimalOffsetConverter)
    assert isolated._units['degC'] is definition


def test_bootstrap_redefinition_of_nonallowlisted_base_units_is_rejected(monkeypatch):
    monkeypatch.setattr(r,'COMMODITY_UNIT_DEFINITIONS',('kilogram = 2 * meter',))
    with pytest.raises(pint.errors.RedefinitionError): _domain_registry._new_registry()


def test_singleton_double_check_publishes_once_when_another_initializer_waits(monkeypatch):
    candidate = _domain_registry.get_registry()
    started,waiting,finish = threading.Event(),threading.Event(),threading.Event()
    calls,published = [],[]
    class TrackedLock:
        def __init__(self): self.lock = threading.RLock(); self.entries = 0
        def __enter__(self):
            self.entries += 1
            if self.entries == 2: waiting.set()
            self.lock.acquire()
            return self
        def __exit__(self,*args): self.lock.release()
    def initialize():
        calls.append('initialize')
        started.set()
        assert finish.wait(10),'test initializer was not released'
        return candidate
    monkeypatch.setattr(r,'_MASTER_REGISTRY',None)
    monkeypatch.setattr(r,'_REGISTRY_LOCK',TrackedLock())
    monkeypatch.setattr(r,'_new_registry',initialize)
    monkeypatch.setattr(pint,'set_application_registry',published.append)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_domain_registry.get_registry)
        assert started.wait(10)
        second = pool.submit(_domain_registry.get_registry)
        assert waiting.wait(10)
        finish.set()
        assert first.result(timeout=10) is candidate
        assert second.result(timeout=10) is candidate
    assert calls == ['initialize'] and published == [candidate]


def test_isolated_context_redefinitions_restore_after_normal_and_exceptional_exit():
    with _domain_registry.sandbox_registry() as isolated:
        context = pint.Context('temporary-definition')
        context.redefine('inch = 0.03 * meter')
        with isolated.context(context):
            assert isolated.Quantity(1,'inch').to('m').magnitude == .03
            with isolated.context(pint.Context('nested-empty')):
                assert isolated.Quantity(1,'inch').to('m').magnitude == .03
        assert isolated.Quantity(1,'inch').to('m').magnitude == .0254
        with pytest.raises(RuntimeError):
            with isolated.context(context): raise RuntimeError('test failure')
        assert isolated.Quantity(1,'inch').to('m').magnitude == .0254
