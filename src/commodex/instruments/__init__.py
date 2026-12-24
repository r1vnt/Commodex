"""Commodex instruments: contractual definitions built on the core foundation.

The instrument layer is organised as families, each in its own subpackage,
stacked on shared infrastructure (lower layers never import higher ones)::

    specifications   commodity, quality and product definitions
    base             common instrument types, terms, legs and payment terms
    lifecycle        contractual events, states and obligations
    observables      benchmarks, fixings, measurements and their resolution
    payoffs          monetary and non-monetary payoff expressions
    cashflows        payments, invoicing, projection and settlement
    spot             spot (prompt) commodity transactions
    forwards         forward commodity commitments
    futures          listed futures contracts, trades and holdings

Subpackages load on first access, so ``import commodex.instruments`` is cheap
and ``commodex.instruments.forwards`` works without a separate import.
:data:`FAMILIES` lists the tradable instrument families; :data:`LAYERS` lists
every subpackage from the bottom of the stack up.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import (
        base,
        cashflows,
        forwards,
        futures,
        lifecycle,
        observables,
        payoffs,
        specifications,
        spot,
    )

#: Every instrument subpackage, from the foundation upwards.
LAYERS = ("specifications", "base", "lifecycle", "observables", "payoffs", "cashflows", "spot", "forwards",
          "futures")
#: The tradable instrument families (the remaining layers are shared infrastructure).
FAMILIES = ("spot", "forwards", "futures")

__all__ = [
    "FAMILIES",
    "LAYERS",
    "base",
    "cashflows",
    "family",
    "forwards",
    "futures",
    "lifecycle",
    "observables",
    "payoffs",
    "specifications",
    "spot",
]


def family(name: str):
    """The subpackage of an instrument family or layer by name, e.g. ``family("forwards")``."""
    if name not in LAYERS:
        raise LookupError(f"Unknown instrument package {name!r}; expected one of {', '.join(LAYERS)}")
    return __getattr__(name)


def __getattr__(name: str):
    if name not in LAYERS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(f".{name}", __name__)
    globals()[name] = module
    return module


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
