"""Conventional static re-exports, four-tier API contracts, and deprecation wrappers."""
import importlib
import types
import pytest

import commodex
import commodex.core
import commodex.core.units as cu
import commodex.units as u
from commodex.units import advanced, experimental


def test_package_namespaces_use_conventional_modules_not_custom_subclasses():
    for mod in (commodex, commodex.core, cu, u, advanced, experimental):
        assert type(mod) is types.ModuleType
    assert commodex.__version__ == "0.1.0"
    assert commodex.core is importlib.import_module("commodex.core")
    assert commodex.units is u
    assert commodex.core.units is cu
    with pytest.raises(AttributeError):
        getattr(commodex, "missing_top_attr")
    with pytest.raises(AttributeError):
        getattr(commodex.core, "missing_core_attr")
    assert u.__all__ == cu.__all__
    for name in u.__all__:
        assert getattr(u, name) is getattr(cu, name)


def test_deprecated_top_level_lookup_warns_and_resolves_advanced_and_experimental():
    for pkg in (u, cu):
        with pytest.warns(DeprecationWarning, match="commodex.units.advanced"):
            assert pkg.calculate_z_factor is advanced.calculate_z_factor
        with pytest.warns(DeprecationWarning, match="commodex.units.experimental"):
            assert pkg.convert_viscosity is experimental.convert_viscosity
        with pytest.raises(AttributeError, match="missing_interface"):
            getattr(pkg, "missing_interface")
