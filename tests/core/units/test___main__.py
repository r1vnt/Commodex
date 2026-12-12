"""The canonical units module exposes the existing conversion CLI."""
from importlib import import_module


def test_public_module_entry_point_binds_the_conversion_cli():
    entry = import_module("commodex.core.units.__main__")
    assert entry.main is import_module("commodex.core.units.cli").main
