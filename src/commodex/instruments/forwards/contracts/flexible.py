"""Permitted choices are contractual inputs, never optimised here."""

from dataclasses import dataclass, replace
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ..exceptions import ForwardValidationError
from ..references import GradeReference, LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardChoices:
    quantity_range: tuple[Decimal, Decimal] | None = None
    locations: tuple[LocationReference, ...] = ()
    grades: tuple[GradeReference, ...] = ()

    def __post_init__(self):
        if self.quantity_range is not None:
            bounds = tuple(_exact_decimal(v) for v in self.quantity_range)
            if len(bounds) != 2 or not 0 <= bounds[0] <= bounds[1]:
                raise ForwardValidationError("Invalid contractual quantity range")
            object.__setattr__(self, "quantity_range", bounds)
        for name, model in (("locations", LocationReference), ("grades", GradeReference)):
            items = tuple(getattr(self, name))
            if not all(isinstance(item, model) for item in items):
                raise ForwardValidationError(f"Invalid eligible {name}")
            object.__setattr__(self, name, items)
        if not (self.quantity_range or self.locations or self.grades):
            raise ForwardValidationError("Specify an eligible election")


def flexible(contract, **choices):
    return replace(contract, choices=ForwardChoices(**choices))
