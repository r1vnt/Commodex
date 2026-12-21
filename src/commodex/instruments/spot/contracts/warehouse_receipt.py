"""Warehouse rights and title transfer documentation."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..references import LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class WarehouseReceiptTransfer:
    warehouse: LocationReference
    receipt_id: str
    title_reference: str

    def __post_init__(self):
        if not isinstance(self.warehouse, LocationReference):
            raise TypeError("Expected a warehouse location")
        for name in ("receipt_id", "title_reference"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
