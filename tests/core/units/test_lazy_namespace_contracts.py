"""Lazy package access must resolve real submodules without recursive lookups."""
from importlib import import_module
import pytest
import commodex
import commodex.core as core
import commodex.core.units as u


@pytest.mark.parametrize('name',['core','units'])
def test_root_lazy_names_resolve_to_canonical_modules(name):
    assert commodex.__getattr__(name) is import_module('commodex.'+name)


def test_core_lazy_units_and_interface_tiers_resolve_without_recursion():
    assert core.__getattr__('units') is u
    for name in ('advanced','experimental'):
        assert u.__getattr__(name) is import_module('commodex.core.units.'+name)


def test_public_module_entry_point_binds_the_conversion_cli():
    entry = import_module('commodex.units.__main__')
    assert entry.main is import_module('commodex.core.units.cli').main


@pytest.mark.parametrize('module',[commodex,core,u])
def test_lazy_namespaces_reject_unknown_names_without_recursion(module):
    with pytest.raises(AttributeError,match='missing_interface'):
        module.__getattr__('missing_interface')
