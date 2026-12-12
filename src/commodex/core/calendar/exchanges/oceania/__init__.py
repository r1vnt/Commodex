"""Oceania discovery over the shared market registry; no schedule inference."""

from ..domain import list_regional_exchanges


def list_exchanges(*, registry=None):
    return list_regional_exchanges("Oceania", registry=registry)


__all__ = ("list_exchanges",)
