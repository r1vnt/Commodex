"""North America discovery over the shared market registry; no schedule inference."""

from ..domain import list_regional_exchanges


def list_exchanges(*, registry=None):
    return list_regional_exchanges("North America", registry=registry)


__all__ = ("list_exchanges",)
