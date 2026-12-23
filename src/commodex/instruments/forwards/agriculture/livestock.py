"""Livestock forwards: future headcount or weight-based deliveries.

Weight-based contracts are priced per unit of live or carcass weight through
the contract price. Headcount contracts are priced per animal through
``price_per_head`` in the contract currency (there is no "head" unit), with
the contract quantity holding the expected total weight.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import is_mass, positive
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import AgriculturalForward

__all__ = ["LivestockBasis", "LivestockForward"]


class LivestockBasis(StrEnum):
    HEADCOUNT = "headcount"
    LIVE_WEIGHT = "live_weight"
    CARCASS_WEIGHT = "carcass_weight"


@dataclass(frozen=True, slots=True, kw_only=True)
class LivestockForward(AgriculturalForward):
    species: str
    basis: LivestockBasis
    headcount: int
    minimum_weight: QuantityAmount | None = None
    maximum_weight: QuantityAmount | None = None
    price_per_head: Decimal | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "species", _text(self.species, "species"))
        object.__setattr__(self, "basis", LivestockBasis(self.basis))
        self.require_quantity_unit(is_mass, "a (live or carcass) mass")
        if type(self.headcount) is not int or self.headcount <= 0:
            raise ForwardValidationError("The headcount is a positive whole number")
        for name in ("minimum_weight", "maximum_weight"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, QuantityAmount) or not is_mass(value.unit)):
                raise ForwardValidationError(f"{name} is a mass per head")
        if self.basis is LivestockBasis.HEADCOUNT:
            if self.price_per_head is None:
                raise ForwardValidationError("A headcount contract states the price per head")
            object.__setattr__(self, "price_per_head", positive(self.price_per_head, "price per head"))
        else:
            if self.price_per_head is not None:
                raise ForwardValidationError("A weight-based contract is priced per unit of weight")
            self.require_price_basis("kg")

    def weight_problems(self, weights: Iterable[QuantityAmount]) -> tuple[str, ...]:
        """Animals outside the agreed per-head weight range, by position."""
        problems = []
        for index, weight in enumerate(weights, start=1):
            if self.minimum_weight is not None and weight.to(self.minimum_weight.unit).exact < self.minimum_weight.exact:
                problems.append(f"animal {index} is below the minimum weight")
            if self.maximum_weight is not None and weight.to(self.maximum_weight.unit).exact > self.maximum_weight.exact:
                problems.append(f"animal {index} is above the maximum weight")
        return tuple(problems)

    def consideration(self, *, head: int, weight: QuantityAmount | None = None, unit_price=None) -> Money:
        """Head x price per head, or weight (on the contract basis) x unit price."""
        if type(head) is not int or head < 0 or head > self.headcount:
            raise ForwardValidationError("Delivered head must be between zero and the contracted headcount")
        currency = self.instrument.pricing_terms.currency
        if self.basis is LivestockBasis.HEADCOUNT:
            return Money(amount=self.price_per_head * head, currency=currency)
        if weight is None or unit_price is None:
            raise MissingForwardInputError(f"Supply the {self.basis.value.replace('_', ' ')} and unit price")
        billed = weight.to(self.instrument.pricing_terms.quotation_unit.split("/", 1)[1])
        return Money(amount=billed.magnitude * _exact_decimal(unit_price, "unit price"), currency=currency)
