"""One entry point for building swaps from validated combinations of shared terms.

Every method delegates to the contract or structure builder that owns the
shape; the factory adds no swap logic of its own::

    SwapFactory.fixed_floating(...)            # contracts.fixed_floating
    SwapFactory.basis(...)                     # contracts.basis
    SwapFactory.differential(...)              # contracts.differential
    SwapFactory.processing(...)                # structures.processing
    SwapFactory.index_return(...)              # contracts.index
    SwapFactory.contract_for_difference(kind=..., ...)   # contracts.contracts_for_difference
    SwapFactory.from_forward_strip(settlements, ...)     # adapters.forward_strips
    SwapFactory.sector("power.peak", swap, ...)          # a registered sector preset
    SwapFactory.from_product(product, ...)     # a registered or given SwapProduct
    SwapFactory.trade(swap, parties=..., ...)  # a SwapTrade mapping roles to parties

A factory bound to a registry (``SwapFactory(registry)``) looks sectors and
products up there; the class methods use the built-in sector table.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from .exceptions import SwapValidationError
from .registry import SwapEntryKind, SwapRegistry, sector_preset

__all__ = ["CFD_KINDS", "SwapFactory"]

CFD_KINDS = ("strike_price", "short_dated_differential")


class SwapFactory:
    """Builds swaps by delegating to the builder that owns each shape."""

    __slots__ = ("registry",)

    def __init__(self, registry: SwapRegistry | None = None):
        if registry is not None and not isinstance(registry, SwapRegistry):
            raise SwapValidationError("A swap factory is bound to a SwapRegistry")
        self.registry = registry

    @staticmethod
    def fixed_floating(**terms):
        from .contracts.fixed_floating import fixed_floating_swap
        return fixed_floating_swap(**terms)

    @staticmethod
    def basis(**terms):
        from .contracts.basis import basis_swap
        return basis_swap(**terms)

    @staticmethod
    def differential(**terms):
        from .contracts.differential import differential_swap
        return differential_swap(**terms)

    @staticmethod
    def processing(**terms):
        from .structures.processing import processing_swap
        return processing_swap(**terms)

    @staticmethod
    def index_return(**terms):
        from .contracts.index import index_swap
        return index_swap(**terms)

    @staticmethod
    def contract_for_difference(*, kind: str, **terms):
        """``kind`` is ``"strike_price"`` (a strike-price contract) or ``"short_dated_differential"``."""
        from .contracts import contracts_for_difference as cfd
        builders = {"strike_price": cfd.strike_price_contract,
                    "short_dated_differential": cfd.short_dated_differential}
        if kind not in builders:
            raise SwapValidationError(f"A contract for difference is one of {', '.join(CFD_KINDS)}; got {kind!r}")
        return builders[kind](**terms)

    @staticmethod
    def from_forward_strip(settlements, **terms):
        """One swap restating a strip of cash-settled forwards; returns the swap and the forwards' references."""
        from .adapters.forward_strips import forward_strip_swap
        return forward_strip_swap(settlements, **terms)

    def sector(self, name: str, swap, **terms):
        """``swap`` wrapped in the sector registered as ``name``, with the sector's own ``terms``.

        Works on the class too: ``SwapFactory.sector(...)`` uses the built-in table.
        """
        registry = self.registry if isinstance(self, SwapFactory) else None
        return sector_preset(name, registry).build(swap, **terms)

    def from_product(self, product, *, instrument_id: str, trade_date, effective_date, termination_date, legs,
                     **terms):
        """A swap of ``product`` (a SwapProduct, or a product id registered with this factory's registry)."""
        if isinstance(product, str):
            if not isinstance(self, SwapFactory) or self.registry is None:
                raise SwapValidationError("Looking a product up by id needs a factory bound to a registry")
            product = self.registry.get(SwapEntryKind.PRODUCT, product)
        return product.create_instrument(instrument_id=instrument_id, trade_date=trade_date,
                                         effective_date=effective_date, termination_date=termination_date,
                                         legs=legs, **terms)

    @staticmethod
    def trade(swap, *, trade_id: str, parties: Mapping, executed_at: datetime, **terms):
        from .base import SwapTrade
        return SwapTrade(trade_id=trade_id, instrument=getattr(swap, "swap", swap), executed_at=executed_at,
                         parties=parties, **terms)


# ``SwapFactory.sector(...)`` and ``SwapFactory.from_product(...)`` also work unbound.
_bound_sector, _bound_product = SwapFactory.sector, SwapFactory.from_product


class _Either:
    """Calls the method bound to an instance, or with a default factory when called on the class."""

    def __init__(self, function):
        self.function = function

    def __get__(self, instance, owner):
        target = instance if instance is not None else owner()
        return self.function.__get__(target, owner)


SwapFactory.sector = _Either(_bound_sector)
SwapFactory.from_product = _Either(_bound_product)
