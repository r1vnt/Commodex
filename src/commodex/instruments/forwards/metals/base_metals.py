"""Base metal forwards: copper, aluminium, zinc, nickel, lead and tin.

Each forward names the metal, its physical shape (cathode, ingot, T-bar,
briquette...), the eligible brands or grades, and how much makes a lot.
Delivery may be on an exact date, on monthly prompts or on irregular
prompts, into an eligible warehouse with its own location differential
(:class:`~.common.MetalDeliveryTerms`); warrants and warehouse receipts
transfer through the delivery layer's warehouse obligations.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ...spot.metals.base_metals import BaseMetal
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import MetalDeliveryTerms, MetalForward

__all__ = ["BaseMetal", "BaseMetalForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseMetalForward(MetalForward):
    metal: BaseMetal
    shape: str
    lot_size: QuantityAmount | None = None
    delivery: MetalDeliveryTerms | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "metal", BaseMetal(self.metal))
        object.__setattr__(self, "shape", _text(self.shape, "shape"))
        if self.lot_size is not None:
            if not isinstance(self.lot_size, QuantityAmount) or self.lot_size.magnitude <= 0:
                raise ForwardValidationError("A lot size is a positive quantity")
            contracted = QuantityAmount(self.instrument.quantity_terms.quantity, self.quantity_unit)
            if self.lots(contracted) is None:
                raise ForwardValidationError("The contract quantity is not a whole number of lots")
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")
        if self.delivery is not None and self.delivery.warehouse_delivery:
            self.require_physical("Warehouse delivery")

    def lots(self, quantity: QuantityAmount) -> int | None:
        """How many whole lots ``quantity`` is, or None if it is not a whole number of lots."""
        if self.lot_size is None:
            raise ForwardValidationError("No lot size is agreed")
        count = quantity.to(self.lot_size.unit).magnitude / self.lot_size.magnitude
        return int(count) if count == count.to_integral_value() else None

    def check_warehouse(self, warehouse: str) -> None:
        if self.delivery is None or not self.delivery.warehouse_delivery:
            raise ForwardValidationError("This forward is not delivered into a warehouse")
        self.delivery.check_location(warehouse)
