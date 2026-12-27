"""Swaps registry: products, price and quantity rules, conventions, sectors, resolvers and generators.

The registry machinery is the shared
:class:`~commodex.instruments.base.support.InstrumentRegistry`
(namespaces, versions, effective dates, aliases, deprecation, duplicate
policies). Swaps supplies only its entry kinds, the value checks for them
and its errors.

A sector entry is a :class:`SectorPreset`: a sector class plus any terms the
name fixes. ``power.peak`` is the base/peak power swap with its product set
to peak; ``power.base_peak`` leaves the product to the caller.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from ..base.support.registry import (
    Deprecation,
    DuplicatePolicy,
    InstrumentRegistry,
    RegistryEntry,
)
from .exceptions import (
    DuplicateSwapRegistrationError,
    SwapRegistryLookupError,
    SwapValidationError,
)

__all__ = ["SECTORS", "Deprecation", "DuplicatePolicy", "SectorPreset", "SwapEntryKind", "SwapRegistry",
           "SwapRegistryEntry", "default_registry", "sector_preset"]


class SwapEntryKind(StrEnum):
    PRODUCT = "product"
    PRICE_RULE = "price_rule"
    QUANTITY_RULE = "quantity_rule"
    CONVENTION = "convention"
    SECTOR = "sector"
    FALLBACK_TERMS = "fallback_terms"
    RESOLVER = "resolver"
    GENERATOR = "generator"
    EXTENSION = "extension"


SwapRegistryEntry = RegistryEntry


@dataclass(frozen=True, slots=True)
class SectorPreset:
    """A sector wrapper and the terms its registered name fixes."""

    sector_class: type
    defaults: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        from .sectors.common import SectorSwap

        if not (isinstance(self.sector_class, type) and issubclass(self.sector_class, SectorSwap)):
            raise SwapValidationError("A sector preset wraps a SectorSwap subclass")
        object.__setattr__(self, "defaults", MappingProxyType(dict(self.defaults)))

    def build(self, swap, **terms):
        """The sector wrapper around ``swap``; ``terms`` may not change what the name fixes."""
        clash = sorted(k for k in terms if k in self.defaults and terms[k] != self.defaults[k])
        if clash:
            raise SwapValidationError(f"{', '.join(clash)} are fixed by this sector name")
        return self.sector_class(swap=swap, **{**self.defaults, **terms})


def _expected():
    from .base import SwapProduct
    from .conventions import SwapConventions
    from .pricing.disruption import FallbackTerms
    from .types import LegPriceRule, LegQuantityRule

    return {SwapEntryKind.PRODUCT: SwapProduct, SwapEntryKind.PRICE_RULE: LegPriceRule,
            SwapEntryKind.QUANTITY_RULE: LegQuantityRule, SwapEntryKind.CONVENTION: SwapConventions,
            SwapEntryKind.SECTOR: SectorPreset, SwapEntryKind.FALLBACK_TERMS: FallbackTerms}


class SwapRegistry(InstrumentRegistry):
    """Thread-safe, instance-local registry of swap building blocks."""

    entry_kinds = SwapEntryKind
    default_namespace = "swaps"
    validation_error = SwapValidationError
    duplicate_error = DuplicateSwapRegistrationError
    missing_error = SwapRegistryLookupError

    def check_value(self, kind, identifier, value, validator):
        if kind is SwapEntryKind.SECTOR and isinstance(value, type):
            raise SwapValidationError("Register a sector as a SectorPreset (wrap the class: SectorPreset(cls))")
        wanted = _expected().get(kind)
        if wanted is not None and not isinstance(value, wanted):
            raise SwapValidationError(f"A {kind.value} entry must be a {wanted.__name__}")
        if kind is SwapEntryKind.PRODUCT and str(value.product_id) != identifier:
            raise SwapValidationError("A product's identifier must be its product_id")
        if kind is SwapEntryKind.RESOLVER:
            from .protocols import SwapResolver

            if not isinstance(value, SwapResolver):
                raise SwapValidationError("A resolver entry must satisfy SwapResolver (a resolve method)")
        super().check_value(kind, identifier, value, validator)

    def register_product(self, product, **options):
        return self.register(SwapEntryKind.PRODUCT, str(product.product_id), product, **options)

    def register_sector(self, name: str, sector_class: type, defaults: Mapping | None = None, **options):
        return self.register(SwapEntryKind.SECTOR, name, SectorPreset(sector_class, defaults or {}), **options)


def _sector_table() -> dict[str, SectorPreset]:
    from .sectors import (
        agriculture,
        environmental,
        freight,
        gas_and_lng,
        industrial,
        metals,
        oil_and_products,
        power,
    )

    classes = [c for module in (agriculture, environmental, freight, gas_and_lng, industrial, metals,
                                oil_and_products, power)
               for c in vars(module).values()
               if isinstance(c, type) and c.__module__ == module.__name__ and isinstance(getattr(c, "sector", None), str)]
    table = {c.sector: SectorPreset(c) for c in classes}
    for product in power.PowerProduct:
        if product is not power.PowerProduct.CUSTOM:
            table[f"power.{product.value}"] = SectorPreset(power.PowerSwap, {"product": product})
    return dict(sorted(table.items()))


class _Sectors:
    """Read-only view of the built-in sector names, loaded on first use."""

    def __getitem__(self, name):
        return _sector_table()[name]

    def __iter__(self):
        return iter(_sector_table())

    def __len__(self):
        return len(_sector_table())

    def __contains__(self, name):
        return name in _sector_table()


SECTORS = _Sectors()


def default_registry() -> SwapRegistry:
    """A new registry holding the built-in sector presets under ``swaps`` (add products and rules to it)."""
    registry = SwapRegistry()
    for name, preset in _sector_table().items():
        registry.register(SwapEntryKind.SECTOR, name, preset)
    return registry


def sector_preset(name: str, registry: SwapRegistry | None = None) -> SectorPreset:
    """The preset for ``name``, from ``registry`` when given, else the built-in table."""
    if registry is not None:
        return registry.get(SwapEntryKind.SECTOR, name)
    table = _sector_table()
    if name not in table:
        raise SwapRegistryLookupError(f"Unknown swap sector {name!r}; known: {', '.join(table)}")
    return table[name]
