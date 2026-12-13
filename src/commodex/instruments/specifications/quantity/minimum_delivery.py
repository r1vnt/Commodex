"""Physical nomination and aggregate contract limits in a named unit."""

from dataclasses import dataclass
from decimal import Decimal

from .validation import number, positive, unit_name


@dataclass(frozen=True, slots=True)
class DeliveryQuantityLimits:
    unit: str
    minimum_nomination: Decimal = Decimal(0)
    maximum_contractual_quantity: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "unit", unit_name(self.unit))
        object.__setattr__(self, "minimum_nomination", number(self.minimum_nomination, "minimum", minimum=0))
        if self.maximum_contractual_quantity is not None:
            maximum = positive(self.maximum_contractual_quantity, "maximum")
            if maximum < self.minimum_nomination:
                raise ValueError("Contractual maximum below minimum nomination")
            object.__setattr__(self, "maximum_contractual_quantity", maximum)

    def validate(self, nomination, *, previously_nominated=0):
        def magnitude(value):
            if hasattr(value, "units"):
                value = Decimal(str(value.to(self.unit).magnitude))
            return number(value, "quantity", minimum=0)

        amount = magnitude(nomination)
        total = amount + magnitude(previously_nominated)
        if amount < self.minimum_nomination:
            raise ValueError("Below minimum physical nomination")
        if self.maximum_contractual_quantity is not None and total > self.maximum_contractual_quantity:
            raise ValueError("Exceeds maximum contractual quantity")
