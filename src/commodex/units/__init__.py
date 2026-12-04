"""Convenient public interface for Commodex units, conversions, and assays."""
from __future__ import annotations

from commodex.core.units import *
from commodex.core.units import INTERFACE_LEVEL, INTERFACE_TIERS, __all__
from commodex.units import advanced, experimental


def __getattr__(name: str):
    """Forward deprecated top-level lookups with a clear DeprecationWarning."""
    import warnings

    if name in experimental.__all__:
        warnings.warn(
            f"Importing {name!r} from {__name__!r} is deprecated; import from 'commodex.units.experimental' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return getattr(experimental, name)
    if name in advanced.__all__:
        warnings.warn(
            f"Importing {name!r} from {__name__!r} is deprecated; import from 'commodex.units.advanced' instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return getattr(advanced, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
