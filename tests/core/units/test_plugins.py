"""User-defined assay plugin protocol, registration, validation, and entry-point discovery."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
from unittest.mock import MagicMock, patch
import pytest

import commodex.core.units as u
from commodex.core.units.advanced import (
    AssayPlugin,
    AssayPluginRegistry,
    discover_entrypoint_plugins,
    get_assay_plugin,
    list_assay_plugins,
    register_assay_plugin,
    unregister_assay_plugin,
)


def test_decorator_class_factory_and_instance_plugins_with_dispatcher_integration():
    reg = AssayPluginRegistry()

    @register_assay_plugin("synthetic_slurry", registry=reg)
    @dataclass(frozen=True)
    class SlurryPlugin:
        name: str = "Synthetic Slurry"
        density_kg_per_l: D = D("1.25")

        def convert_quantity(self, quantity, target_unit, *, basis=None):
            liters = quantity.to("liter").magnitude
            return u.Q_(liters * self.density_kg_per_l, "kg").to(target_unit)

    inst = get_assay_plugin("synthetic_slurry", registry=reg)
    assert isinstance(inst, AssayPlugin)
    assert list_assay_plugins(registry=reg) == ("synthetic_slurry",)

    # Automatic @validated_assay wrapping rejects NaN parameters on custom plugin classes
    with pytest.raises(ValueError):
        get_assay_plugin("synthetic_slurry", float("nan"), registry=reg)

    # Register globally and invoke through u.convert(..., assay="plugin_name")
    register_assay_plugin("test_global_slurry", SlurryPlugin(), overwrite=True)
    try:
        res = u.convert(u.Q_(D(100), "liter"), "kg", assay="test_global_slurry", return_metadata=True)
        assert res.quantity == u.Q_(D("125.00"), "kg")
        with pytest.raises(TypeError, match="already-instantiated"):
            get_assay_plugin("test_global_slurry", D("1.5"))
    finally:
        unregister_assay_plugin("test_global_slurry")

    # Factory registration
    reg.register("brent_factory", lambda: u.CrudeAssay.brent())
    assert reg.resolve("brent_factory") == u.CrudeAssay.brent()


def test_plugin_error_contracts_and_entrypoint_discovery():
    reg = AssayPluginRegistry()

    class InvalidClass:
        pass

    with pytest.raises(ValueError):
        reg.register("  ", InvalidClass)
    with pytest.raises(TypeError):
        reg.register("bad_cls", InvalidClass)
    with pytest.raises(TypeError):
        reg.register("bad_inst", object())

    reg.register("bad_factory", lambda: object())
    with pytest.raises(TypeError, match="valid assay"):
        reg.resolve("bad_factory")
    with pytest.raises(ValueError, match="already registered"):
        reg.register("bad_factory", lambda: u.CrudeAssay.brent())
    with pytest.raises(KeyError):
        reg.resolve("missing")
    with pytest.raises(KeyError):
        reg.unregister("missing")

    fake_ep = MagicMock()
    fake_ep.name = "ep_brent"
    fake_ep.load.return_value = u.CrudeAssay.brent
    with patch("importlib.metadata.entry_points", return_value=[fake_ep]):
        loaded = discover_entrypoint_plugins(registry=reg)
    assert loaded == ("ep_brent",)
    assert reg.resolve("ep_brent") == u.CrudeAssay.brent()
