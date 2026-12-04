"""Commodex core domain packages."""
from __future__ import annotations

__all__ = ("calendar", "units")


def __getattr__(name: str):
    if name in {"calendar", "units"}:
        from importlib import import_module

        return import_module(f"commodex.core.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
