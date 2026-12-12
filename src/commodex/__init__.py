"""Commodex physical and financial commodity measurement and conversion library."""
from __future__ import annotations

__version__ = "0.1.0"

__all__ = ("__version__", "core")


def __getattr__(name: str):
    if name == "core":
        from importlib import import_module

        return import_module(f"commodex.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
