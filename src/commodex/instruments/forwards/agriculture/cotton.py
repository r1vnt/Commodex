"""Cotton forwards: fibre quality, delivery periods and grade adjustments.

Grade and staple differentials are signed per-unit amounts against the base
quality, supplied as contract tables (no built-in grade schedule).
Micronaire outside the premium range attracts the agreed discount.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import is_mass
from ..exceptions import ForwardValidationError, MissingForwardInputError
from .common import AgriculturalForward

__all__ = ["CottonForward"]


def _table(values, name):
    table = {_text(k, name): _exact_decimal(v, f"{name} differential") for k, v in dict(values).items()}
    return MappingProxyType(table)


@dataclass(frozen=True, slots=True, kw_only=True)
class CottonForward(AgriculturalForward):
    base_grade: str
    base_staple: str
    grade_differentials: Mapping[str, Decimal] = field(default_factory=dict)
    staple_differentials: Mapping[str, Decimal] = field(default_factory=dict)
    micronaire_range: tuple[Decimal, Decimal] | None = None
    micronaire_discount: Decimal = Decimal(0)

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        object.__setattr__(self, "base_grade", _text(self.base_grade, "base grade"))
        object.__setattr__(self, "base_staple", _text(self.base_staple, "base staple"))
        grades = dict(_table(self.grade_differentials, "grade"))
        staples = dict(_table(self.staple_differentials, "staple"))
        if grades.setdefault(self.base_grade, Decimal(0)) != 0 or staples.setdefault(self.base_staple, Decimal(0)) != 0:
            raise ForwardValidationError("The base grade and staple carry no differential")
        object.__setattr__(self, "grade_differentials", MappingProxyType(grades))
        object.__setattr__(self, "staple_differentials", MappingProxyType(staples))
        if self.micronaire_range is not None:
            low, high = (_exact_decimal(v, "micronaire") for v in self.micronaire_range)
            if low >= high:
                raise ForwardValidationError("The micronaire range must be increasing")
            object.__setattr__(self, "micronaire_range", (low, high))
        discount = _exact_decimal(self.micronaire_discount, "micronaire discount")
        if discount < 0:
            raise ForwardValidationError("The micronaire discount is stated as a positive amount")
        object.__setattr__(self, "micronaire_discount", discount)

    def quality_adjustment(self, *, grade: str, staple: str, micronaire=None) -> Decimal:
        """Signed per-unit adjustment for a classed bale or lot."""
        if grade not in self.grade_differentials:
            raise ForwardValidationError(f"Grade {grade} is not in the contract's grade table")
        if staple not in self.staple_differentials:
            raise ForwardValidationError(f"Staple {staple} is not in the contract's staple table")
        total = self.grade_differentials[grade] + self.staple_differentials[staple]
        if self.micronaire_range is not None:
            if micronaire is None:
                raise MissingForwardInputError("Micronaire reading required")
            low, high = self.micronaire_range
            if not low <= _exact_decimal(micronaire, "micronaire") <= high:
                total -= self.micronaire_discount
        return total
