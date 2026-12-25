"""Futures registry: products, conventions and rules, by namespace, version and effective date.

The registry machinery is the shared
:class:`~commodex.instruments.base.support.InstrumentRegistry`. Futures
supplies only its entry kinds, the value checks for them and its errors.
"""

from __future__ import annotations

from enum import StrEnum

from ..base.support.registry import (
    Deprecation,
    DuplicatePolicy,
    InstrumentRegistry,
    RegistryEntry,
)
from .base import FuturesProduct
from .exceptions import (
    DuplicateFuturesRegistrationError,
    FuturesRegistryLookupError,
    FuturesValidationError,
)

__all__ = ["SECTORS", "Deprecation", "DuplicatePolicy", "FuturesEntryKind", "FuturesRegistry", "FuturesRegistryEntry",
           "default_registry", "sector_class"]


class FuturesEntryKind(StrEnum):
    PRODUCT = "product"
    CONVENTION = "convention"
    MARKET_CONVENTION = "market_convention"
    CASCADE_RULE = "cascade_rule"
    DEADLINE_RULES = "deadline_rules"
    PRICE_LIMITS = "price_limits"
    POSITION_LIMIT = "position_limit"
    MARGIN_POLICY = "margin_policy"
    DELIVERY_RULES = "delivery_rules"
    SECTOR = "sector"
    ROLL_DEFINITION = "roll_definition"
    CONTINUOUS_DEFINITION = "continuous_definition"
    RESOLVER = "resolver"
    GENERATOR = "generator"
    EXTENSION = "extension"


FuturesRegistryEntry = RegistryEntry


def _expected():
    from ...core.calendar.rolling.types import RollStrategySpec
    from .continuous.definition import ContinuousSeriesDefinition
    from .expiry.cascading import CascadeRule
    from .expiry.deadlines import DeadlineRule
    from .margin.calls import CallPolicy
    from .positions.limits import PositionLimitLevel
    from .quotation.price_limits import FuturesPriceLimits

    return {FuturesEntryKind.ROLL_DEFINITION: RollStrategySpec,
            FuturesEntryKind.CONTINUOUS_DEFINITION: ContinuousSeriesDefinition, FuturesEntryKind.PRODUCT: FuturesProduct, FuturesEntryKind.CASCADE_RULE: CascadeRule,
            FuturesEntryKind.PRICE_LIMITS: FuturesPriceLimits, FuturesEntryKind.POSITION_LIMIT: PositionLimitLevel,
            FuturesEntryKind.MARGIN_POLICY: CallPolicy}, DeadlineRule


class FuturesRegistry(InstrumentRegistry):
    """Thread-safe, instance-local registry of futures building blocks."""

    entry_kinds = FuturesEntryKind
    default_namespace = "futures"
    validation_error = FuturesValidationError
    duplicate_error = DuplicateFuturesRegistrationError
    missing_error = FuturesRegistryLookupError

    def check_value(self, kind, identifier, value, validator):
        expected, deadline_rule = _expected()
        wanted = expected.get(kind)
        if wanted is not None and not isinstance(value, wanted):
            raise FuturesValidationError(f"A {kind.value} entry must be a {wanted.__name__}")
        if kind is FuturesEntryKind.DEADLINE_RULES and (
                not isinstance(value, tuple) or not value or not all(isinstance(r, deadline_rule) for r in value)):
            raise FuturesValidationError("A deadline_rules entry is a non-empty tuple of DeadlineRule records")
        if kind is FuturesEntryKind.PRODUCT and str(value.product_id) != identifier:
            raise FuturesValidationError("A product's identifier must be its product_id")
        if kind is FuturesEntryKind.SECTOR and not (isinstance(value, type) and issubclass(value, _sector_base())):
            raise FuturesValidationError("A sector entry is a SectorContract subclass")
        if kind is FuturesEntryKind.CASCADE_RULE and value.rule_id != identifier:
            raise FuturesValidationError("A cascade rule's identifier must be its rule_id")
        super().check_value(kind, identifier, value, validator)

    def register_product(self, product: FuturesProduct, **options):
        return self.register(FuturesEntryKind.PRODUCT, str(product.product_id), product, **options)

    def register_cascade_rule(self, rule, **options):
        return self.register(FuturesEntryKind.CASCADE_RULE, rule.rule_id, rule, **options)

    def cascade_map(self, *, namespace=None):
        """Every registered cascade rule as a :class:`~.expiry.cascading.CascadeMap`."""
        from .expiry.cascading import CascadeMap

        return CascadeMap(rules=tuple(e.value for e in self.list_entries(FuturesEntryKind.CASCADE_RULE,
                                                                       namespace=namespace)))


def _sector_base():
    from .sectors.common import SectorContract

    return SectorContract


def _sector_table():
    from .sectors import (
        agriculture,
        energy,
        environmental,
        freight,
        industrial,
        livestock_and_dairy,
        metals,
    )
    from .sectors import power_and_gas as pg

    return {
        "energy.crude_oil": energy.CrudeOilFuture, "energy.refined_products": energy.RefinedProductFuture,
        "energy.coal": energy.CoalFuture, "energy.lng": energy.LngFuture, "energy.biofuels": energy.BiofuelFuture,
        "power_and_gas.power": pg.PowerFuture, "power_and_gas.gas": pg.GasFuture,
        "metals.base": metals.BaseMetalFuture, "metals.precious": metals.PreciousMetalFuture,
        "metals.ferrous": metals.FerrousFuture, "metals.battery": metals.BatteryMetalFuture,
        "agriculture.grains": agriculture.GrainFuture, "agriculture.softs": agriculture.SoftFuture,
        "livestock_and_dairy.livestock": livestock_and_dairy.LivestockFuture,
        "livestock_and_dairy.dairy": livestock_and_dairy.DairyFuture,
        "environmental.carbon_allowances": environmental.CarbonAllowanceFuture,
        "environmental.offsets": environmental.OffsetFuture,
        "freight.freight": freight.FreightFuture, "industrial.industrial": industrial.IndustrialFuture,
    }


class _Sectors:
    """Read-only view of the built-in sector names, loaded on first use."""

    def __getitem__(self, name):
        return _sector_table()[name]

    def __iter__(self):
        return iter(sorted(_sector_table()))

    def __len__(self):
        return len(_sector_table())

    def __contains__(self, name):
        return name in _sector_table()


SECTORS = _Sectors()


def default_registry() -> FuturesRegistry:
    """A new registry holding the built-in sector wrappers under ``futures`` (add products and rules to it)."""
    registry = FuturesRegistry()
    for name, cls in _sector_table().items():
        registry.register(FuturesEntryKind.SECTOR, name, cls)
    return registry


def sector_class(name: str, registry: FuturesRegistry | None = None):
    """The sector wrapper for ``name``, from ``registry`` when given, else the built-in table."""
    if registry is not None:
        return registry.get(FuturesEntryKind.SECTOR, name)
    table = _sector_table()
    if name not in table:
        raise FuturesRegistryLookupError(f"Unknown sector {name!r}; known: {', '.join(sorted(table))}")
    return table[name]
