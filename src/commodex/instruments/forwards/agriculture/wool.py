"""Wool forwards: future clip deliveries and quality characteristics.

Greasy wool is weighed as shorn; clean weight is greasy weight times the
measured clean yield. The contract states which basis it is priced on.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import fraction, is_mass, positive
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import AgriculturalForward

__all__ = ["WoolBasis", "WoolForward"]


class WoolBasis(StrEnum):
    GREASY = "greasy"
    CLEAN = "clean"


@dataclass(frozen=True, slots=True, kw_only=True)
class WoolForward(AgriculturalForward):
    clip_reference: str
    basis: WoolBasis
    maximum_micron: Decimal
    minimum_staple_mm: Decimal | None = None
    maximum_vegetable_matter_pct: Decimal | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "clip_reference", _text(self.clip_reference, "clip"))
        object.__setattr__(self, "basis", WoolBasis(self.basis))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        object.__setattr__(self, "maximum_micron", positive(self.maximum_micron, "micron"))
        for name in ("minimum_staple_mm", "maximum_vegetable_matter_pct"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, positive(getattr(self, name), name))

    @staticmethod
    def clean_weight(greasy: QuantityAmount, yield_fraction) -> QuantityAmount:
        return greasy.scaled(fraction(yield_fraction, "clean yield"))

    def quality_problems(self, *, micron, staple_mm=None, vegetable_matter_pct=None) -> tuple[str, ...]:
        problems = []
        if _exact_decimal(micron, "micron") > self.maximum_micron:
            problems.append(f"{micron} micron is coarser than {self.maximum_micron}")
        for value, limit, label, worse in ((staple_mm, self.minimum_staple_mm, "staple length", -1),
                                           (vegetable_matter_pct, self.maximum_vegetable_matter_pct,
                                            "vegetable matter", 1)):
            if limit is None:
                continue
            if value is None:
                problems.append(f"{label} not reported")
            elif (_exact_decimal(value, label) - limit) * worse > 0:
                problems.append(f"{label} {value} is outside the limit {limit}")
        return tuple(problems)

    def consideration(self, greasy: QuantityAmount, *, unit_price, yield_fraction=None) -> Money:
        """Priced on greasy weight, or on clean weight from the measured yield."""
        if self.basis is WoolBasis.CLEAN:
            if yield_fraction is None:
                raise ForwardValidationError("A clean-basis price needs the measured yield")
            greasy = self.clean_weight(greasy, yield_fraction)
        terms = self.instrument.pricing_terms
        billed = greasy.to(terms.quotation_unit.split("/", 1)[1])
        return Money(amount=billed.magnitude * _exact_decimal(unit_price, "unit price"), currency=terms.currency)
