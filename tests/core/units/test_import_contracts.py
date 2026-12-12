"""Conventional static re-exports, four-tier API contracts, and deprecation wrappers."""
import importlib
import types
import pytest

import commodex
import commodex.core
import commodex.core.units as u
from commodex.core.units import advanced, experimental


def test_package_namespaces_use_conventional_modules_not_custom_subclasses():
    for mod in (commodex, commodex.core, u, advanced, experimental):
        assert type(mod) is types.ModuleType
    assert commodex.__version__ == "0.1.0"
    assert commodex.core is importlib.import_module("commodex.core")
    assert commodex.core.units is u
    assert importlib.util.find_spec("commodex.units") is None
    assert "units" not in commodex.__all__
    with pytest.raises(AttributeError):
        getattr(commodex, "units")
    with pytest.raises(AttributeError):
        getattr(commodex, "missing_top_attr")
    with pytest.raises(AttributeError):
        getattr(commodex.core, "missing_core_attr")
    assert len(u.__all__) == len(set(u.__all__))
    assert all(hasattr(u, name) for name in u.__all__)


def test_deprecated_top_level_lookup_warns_and_resolves_advanced_and_experimental():
    for pkg in (u,):
        with pytest.warns(DeprecationWarning, match="commodex.core.units.advanced"):
            assert pkg.calculate_z_factor is advanced.calculate_z_factor
        with pytest.warns(DeprecationWarning, match="commodex.core.units.experimental"):
            assert pkg.convert_viscosity is experimental.convert_viscosity
        with pytest.raises(AttributeError, match="missing_interface"):
            getattr(pkg, "missing_interface")
