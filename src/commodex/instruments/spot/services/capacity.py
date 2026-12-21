"""Prompt reservations and separately identified capacity rights."""

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from .common import ServiceSpot


class CapacityKind(StrEnum):
    RESERVATION = "reservation"
    TRANSFERABLE_RIGHT = "transferable_right"


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacitySpot(ServiceSpot):
    kind: CapacityKind
    entitlement_reference: str | None = None

    def __post_init__(self):
        ServiceSpot.__post_init__(self)
        object.__setattr__(self, "kind", CapacityKind(self.kind))
        if self.terms.reserved_capacity is None:
            raise SpotValidationError("Capacity terms require an explicit reserved capacity")
        if self.kind == CapacityKind.TRANSFERABLE_RIGHT:
            if self.entitlement_reference is None:
                raise SpotValidationError("Identify the transferable right")
            object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "capacity right"))
        elif self.entitlement_reference is not None:
            raise SpotValidationError("Select transferable_right to identify a capacity entitlement")
