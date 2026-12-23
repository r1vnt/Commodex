"""Reservation of future infrastructure capacity.

A plain reservation or a separately identified (and possibly transferable)
capacity right, on a firm or interruptible basis. Interruptible capacity
carries no availability obligation. Capacity trading, secondary markets and
auction mechanics belong to a dedicated Capacity instrument family.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from ...spot.services.capacity import CapacityKind
from ..exceptions import ForwardValidationError
from .common import ServiceCommitment

__all__ = ["CapacityFirmness", "CapacityKind", "InfrastructureCapacity"]


class CapacityFirmness(StrEnum):
    FIRM = "firm"
    INTERRUPTIBLE = "interruptible"


@dataclass(frozen=True, slots=True, kw_only=True)
class InfrastructureCapacity(ServiceCommitment):
    dedicated_family = "capacity"

    asset: str
    kind: CapacityKind = CapacityKind.RESERVATION
    firmness: CapacityFirmness = CapacityFirmness.FIRM
    entitlement_reference: str | None = None

    def __post_init__(self):
        ServiceCommitment.__post_init__(self)
        object.__setattr__(self, "asset", _text(self.asset, "asset"))
        object.__setattr__(self, "kind", CapacityKind(self.kind))
        object.__setattr__(self, "firmness", CapacityFirmness(self.firmness))
        if self.kind is CapacityKind.TRANSFERABLE_RIGHT:
            if self.entitlement_reference is None:
                raise ForwardValidationError("Identify the transferable capacity right")
            object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "capacity right"))
        elif self.entitlement_reference is not None:
            raise ForwardValidationError("Only a transferable right carries an entitlement reference")
        if self.firmness is CapacityFirmness.INTERRUPTIBLE and self.availability is not None:
            raise ForwardValidationError("Interruptible capacity carries no availability obligation")
