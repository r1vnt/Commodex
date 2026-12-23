"""Freight routes, vessel classes and rate bases.

A freight rate is quoted on one of three bases:

* **voyage** -- currency per tonne of cargo on a route (e.g. a dry bulk
  iron ore route), quantity in tonnes;
* **time charter** -- currency per day of vessel hire (a time-charter route
  or basket), quantity in days;
* **Worldscale** -- points against a published flat rate for the route and
  year; ``points / 100 x flat rate`` gives currency per tonne.

:class:`FreightRoute` names the route, its regions, vessel class, rate basis
and the index that publishes it. A basket route (a time-charter average of
several routes) lists its components and weights. Route and index
identifiers are opaque references; no provider's data is assumed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import is_mass
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount

__all__ = [
    "FreightRateBasis",
    "FreightRoute",
    "VesselClass",
    "WorldscaleFlatRates",
    "quantity_unit_for",
    "rate_unit_for",
]


class FreightRateBasis(StrEnum):
    VOYAGE = "voyage"
    TIME_CHARTER = "time_charter"
    WORLDSCALE = "worldscale"


def rate_unit_for(basis: FreightRateBasis | str, currency: str) -> str:
    """The quotation unit of a rate in ``currency`` (Worldscale settles per tonne)."""
    basis = FreightRateBasis(basis)
    return f"{currency}/day" if basis is FreightRateBasis.TIME_CHARTER else f"{currency}/tonne"


def quantity_unit_for(basis: FreightRateBasis | str) -> str:
    return "day" if FreightRateBasis(basis) is FreightRateBasis.TIME_CHARTER else "tonne"


@dataclass(frozen=True, slots=True, kw_only=True)
class VesselClass:
    """A vessel size class (e.g. Capesize, Panamax, VLCC), optionally with a deadweight range in tonnes."""

    class_id: str
    minimum_dwt: Decimal | None = None
    maximum_dwt: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "class_id", _text(self.class_id, "vessel class"))
        for name in ("minimum_dwt", "maximum_dwt"):
            if getattr(self, name) is not None:
                value = _exact_decimal(getattr(self, name), name)
                if value <= 0:
                    raise ForwardValidationError(f"{name} must be positive")
                object.__setattr__(self, name, value)
        if self.minimum_dwt and self.maximum_dwt and self.minimum_dwt > self.maximum_dwt:
            raise ForwardValidationError("The minimum deadweight cannot exceed the maximum")

    def admits(self, dwt) -> bool:
        value = _exact_decimal(dwt, "deadweight")
        return (self.minimum_dwt is None or value >= self.minimum_dwt) and (
            self.maximum_dwt is None or value <= self.maximum_dwt)


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightRoute:
    """A published freight route or basket.

    ``index_id`` is the observable that publishes the route's daily rate.
    ``cargo_size`` is the route's standard cargo for voyage and Worldscale
    routes. ``components`` maps route ids to weights for a basket.
    """

    route_id: str
    vessel_class: VesselClass
    basis: FreightRateBasis
    index_id: str
    load_region: str | None = None
    discharge_region: str | None = None
    cargo_size: QuantityAmount | None = None
    components: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "route_id", _text(self.route_id, "route_id"))
        if not isinstance(self.vessel_class, VesselClass):
            raise ForwardValidationError("Expected a vessel class")
        object.__setattr__(self, "basis", FreightRateBasis(self.basis))
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        for name in ("load_region", "discharge_region"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.cargo_size is not None:
            if self.basis is FreightRateBasis.TIME_CHARTER:
                raise ForwardValidationError("A time-charter route has no cargo size")
            if not isinstance(self.cargo_size, QuantityAmount) or self.cargo_size.magnitude <= 0 \
                    or not is_mass(self.cargo_size.unit):
                raise ForwardValidationError("A cargo size is a positive mass")
        weights = {_text(k, "component route"): _exact_decimal(v, f"{k} weight")
                   for k, v in dict(self.components).items()}
        if weights:
            if any(w <= 0 for w in weights.values()) or sum(weights.values()) != 1:
                raise ForwardValidationError("Basket weights must be positive and sum to one")
            if self.route_id in weights:
                raise ForwardValidationError("A basket cannot contain itself")
        object.__setattr__(self, "components", MappingProxyType(weights))

    @property
    def is_basket(self) -> bool:
        return bool(self.components)

    def rate_unit(self, currency: str) -> str:
        return rate_unit_for(self.basis, currency)

    @property
    def quantity_unit(self) -> str:
        return quantity_unit_for(self.basis)

    def basket_rate(self, component_rates: Mapping[str, object]) -> Decimal:
        """The weighted basket rate from each component route's rate."""
        if not self.is_basket:
            raise ForwardValidationError(f"{self.route_id} is not a basket route")
        if missing := set(self.components) - set(component_rates):
            raise MissingForwardInputError(f"Missing component rates {sorted(missing)}")
        return sum((w * _exact_decimal(component_rates[r], r) for r, w in self.components.items()), Decimal(0))


@dataclass(frozen=True, slots=True)
class WorldscaleFlatRates:
    """Published flat rates (currency per tonne) for one route, by year."""

    route_id: str
    currency: str
    rates: Mapping[int, Decimal]

    def __post_init__(self):
        object.__setattr__(self, "route_id", _text(self.route_id, "route_id"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        rates = {int(y): _exact_decimal(v, f"{y} flat rate") for y, v in dict(self.rates).items()}
        if not rates or any(v <= 0 for v in rates.values()):
            raise ForwardValidationError("Flat rates must be positive")
        object.__setattr__(self, "rates", MappingProxyType(rates))

    def flat_rate(self, year: int) -> Decimal:
        if year not in self.rates:
            raise MissingForwardInputError(f"No {year} flat rate for {self.route_id}")
        return self.rates[year]

    def to_rate(self, points, year: int) -> Decimal:
        """Worldscale points as currency per tonne: points / 100 x the year's flat rate."""
        return _exact_decimal(points, "Worldscale points") / 100 * self.flat_rate(year)
