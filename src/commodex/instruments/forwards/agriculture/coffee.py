"""Coffee forwards: origin, grade, shipment period and differential pricing.

The physical price is ``reference + differential``. The differential is fixed
at trade, while the reference (a futures month or other benchmark) is often
fixed later: attach a :class:`~.common.BasisContract` for price-to-be-fixed
contracts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import is_mass
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["CoffeeForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CoffeeForward(AgriculturalForward):
    species: str
    grade: str
    shipment_start: date
    shipment_end: date
    differential: Decimal | None = None
    reference_contract: str | None = None
    screen_size: int | None = None
    maximum_defects: int | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        for name in ("species", "grade"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if not self.origins:
            raise ForwardValidationError("Coffee is contracted by origin: name the eligible origins")
        if self.shipment_end < self.shipment_start:
            raise ForwardValidationError("The shipment period ends before it starts")
        if self.differential is not None:
            object.__setattr__(self, "differential", _exact_decimal(self.differential, "differential"))
            if self.reference_contract is None:
                raise ForwardValidationError("A differential names its reference contract")
        if self.reference_contract is not None:
            object.__setattr__(self, "reference_contract", _text(self.reference_contract, "reference contract"))
        for name in ("screen_size", "maximum_defects"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise ForwardValidationError(f"{name} is a whole number")

    def check_shipment(self, shipped_on: date) -> None:
        if not self.shipment_start <= shipped_on <= self.shipment_end:
            raise ForwardValidationError(f"Shipped on {shipped_on}, outside the shipment period")

    def physical_price(self, reference_price) -> Decimal:
        if self.differential is None:
            raise ForwardValidationError("No differential is agreed")
        return _exact_decimal(reference_price, "reference price") + self.differential

    def grade_problems(self, *, screen_size: int | None, defects: int | None) -> tuple[str, ...]:
        problems = []
        if self.screen_size is not None:
            if screen_size is None:
                problems.append("screen size not reported")
            elif screen_size < self.screen_size:
                problems.append(f"screen {screen_size} is below {self.screen_size}")
        if self.maximum_defects is not None:
            if defects is None:
                problems.append("defect count not reported")
            elif defects > self.maximum_defects:
                problems.append(f"{defects} defects exceed {self.maximum_defects}")
        return tuple(problems)
