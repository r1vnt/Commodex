"""LPG cargo forwards: propane, butane and mixed cargoes priced on their composition.

* A :class:`LPGComposition` states the contractual share of each component
  by mass. A propane or butane cargo has a single component; a mixed cargo
  has two or more, and the shares must sum to one.
* :func:`composition_price` prices a cargo as the composition-weighted sum
  of each component's benchmark plus a premium, using the pricing layer's
  multi-index rule.
* Quantities are mass-based: the contract quantity and the payable quantity
  are masses, measured at the agreed handover (loading or discharge).
* Loading and delivery windows come from forward :class:`CargoTerms`.
* Freight and location adjustments are signed per-unit price adjustments.
  Freight economics themselves stay in a separate linked obligation or
  instrument, named by ``freight_obligation``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.pricing import PriceAdjustment, PriceFixing
from ..delivery.cargo import CargoTerms
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..pricing.indexed import multi_index_price
from ..quantities.fixed import QuantityAmount
from .common import EnergyForward, adjusted_price, is_mass

__all__ = ["LPGCargoType", "LPGComponent", "LPGComposition", "LPGForward", "composition_price"]


class LPGComponent(StrEnum):
    PROPANE = "propane"
    BUTANE = "butane"
    ISOBUTANE = "isobutane"
    NORMAL_BUTANE = "normal_butane"


class LPGCargoType(StrEnum):
    PROPANE = "propane"
    BUTANE = "butane"
    MIXED = "mixed"


_BUTANES = frozenset({LPGComponent.BUTANE, LPGComponent.ISOBUTANE, LPGComponent.NORMAL_BUTANE})


@dataclass(frozen=True, slots=True)
class LPGComposition:
    """Contractual component shares by mass, summing exactly to one."""

    shares: Mapping[LPGComponent, Decimal] = field(default_factory=dict)

    def __post_init__(self):
        shares = {LPGComponent(k): _exact_decimal(v, "component share") for k, v in dict(self.shares).items()}
        if not shares or any(v <= 0 for v in shares.values()) or sum(shares.values()) != Decimal(1):
            raise ForwardValidationError("Component shares must be positive and sum to one")
        object.__setattr__(self, "shares", MappingProxyType(shares))

    @property
    def components(self) -> tuple[LPGComponent, ...]:
        return tuple(self.shares)

    def masses(self, total: QuantityAmount) -> dict[LPGComponent, QuantityAmount]:
        """Each component's contractual mass in ``total``."""
        if not is_mass(total.unit):
            raise ForwardValidationError("LPG composition applies to a mass")
        return {component: total.scaled(share) for component, share in self.shares.items()}


def composition_price(composition: LPGComposition, fixings: Mapping[LPGComponent, PriceFixing], *, premium=0,
                      **quotation):
    """``sum share_i x benchmark_i + premium``: a cargo priced on its contractual composition."""
    missing = set(composition.components) - set(map(LPGComponent, fixings))
    if missing:
        raise ForwardValidationError(f"No benchmark for {', '.join(sorted(missing))}")
    by_component = {LPGComponent(k): v for k, v in fixings.items()}
    return multi_index_price([(by_component[c], share) for c, share in composition.shares.items()],
                             differential=premium, **quotation)


@dataclass(frozen=True, slots=True, kw_only=True)
class LPGForward(EnergyForward):
    cargo_type: LPGCargoType
    composition: LPGComposition
    cargo: CargoTerms | None = None
    payable_stage: str = "loaded"
    freight_adjustment: PriceAdjustment | None = None
    location_adjustments: tuple[PriceAdjustment, ...] = ()
    freight_obligation: str | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "cargo_type", LPGCargoType(self.cargo_type))
        object.__setattr__(self, "location_adjustments", tuple(self.location_adjustments))
        if not isinstance(self.composition, LPGComposition):
            raise ForwardValidationError("Expected an LPG composition")
        components = set(self.composition.components)
        if self.cargo_type is LPGCargoType.PROPANE and components != {LPGComponent.PROPANE}:
            raise ForwardValidationError("A propane cargo is all propane; use a mixed cargo otherwise")
        if self.cargo_type is LPGCargoType.BUTANE and (len(components) != 1 or not components <= _BUTANES):
            raise ForwardValidationError("A butane cargo has a single butane component")
        if self.cargo_type is LPGCargoType.MIXED and len(components) < 2:
            raise ForwardValidationError("A mixed cargo has at least two components")
        if self.cargo is not None:
            self.require_physical("LPG cargo terms")
            if not isinstance(self.cargo, CargoTerms) or self.cargo.instrument_id != self.instrument.instrument_id:
                raise ForwardValidationError("Expected this forward's cargo terms")
            if not is_mass(self.cargo.expected_quantity.unit):
                raise ForwardValidationError("An LPG cargo's expected quantity is a mass")
        if self.payable_stage not in ("loaded", "discharged"):
            raise ForwardValidationError("The payable LPG mass is measured at loading or discharge")
        if self.freight_adjustment is not None and not isinstance(self.freight_adjustment, PriceAdjustment):
            raise ForwardValidationError("Expected a freight price adjustment")
        if any(not isinstance(a, PriceAdjustment) or a.kind != "location" for a in self.location_adjustments):
            raise ForwardValidationError("Expected location price adjustments")
        if self.freight_obligation is not None:
            _text(self.freight_obligation, "freight obligation")
        self.require_price_basis("kg")
        self.require_quantity_unit(is_mass, "a mass")

    def payable_mass(self, *, loaded: QuantityAmount | None = None,
                     discharged: QuantityAmount | None = None) -> QuantityAmount:
        """The measured mass at the contractual payable handover."""
        chosen = loaded if self.payable_stage == "loaded" else discharged
        if chosen is None:
            raise MissingForwardInputError(f"No {self.payable_stage} mass measured")
        if not is_mass(chosen.unit):
            raise ForwardValidationError("LPG payable quantity is a mass")
        return chosen

    def component_masses(self, total: QuantityAmount) -> dict[LPGComponent, QuantityAmount]:
        return self.composition.masses(total)

    def priced_terms(self):
        """The contract price rule plus agreed freight and location adjustments."""
        extra = (*((self.freight_adjustment,) if self.freight_adjustment else ()), *self.location_adjustments)
        return adjusted_price(self.instrument.pricing_terms, extra)
