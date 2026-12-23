"""Reservation of future storage services.

A storage commitment reserves space (tank, cavern, warehouse) from a future
commencement date, usually with injection and withdrawal rates. Inventory
and rate checks use supplied figures. Full storage contracts (ratchets,
inventory valuation, intrinsic and extrinsic value) belong to a dedicated
Storage instrument family.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import FlowRate, QuantityAmount
from .common import ServiceCommitment

__all__ = ["StorageCommitment"]


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageCommitment(ServiceCommitment):
    dedicated_family = "storage"

    facility: str
    space_reference: str | None = None
    injection_rate: FlowRate | None = None
    withdrawal_rate: FlowRate | None = None

    def __post_init__(self):
        ServiceCommitment.__post_init__(self)
        if not isinstance(self.reserved_capacity, QuantityAmount):
            raise ForwardValidationError("Storage reserves an amount of space")
        object.__setattr__(self, "facility", _text(self.facility, "facility"))
        if self.space_reference is not None:
            object.__setattr__(self, "space_reference", _text(self.space_reference, "space reference"))
        for name in ("injection_rate", "withdrawal_rate"):
            rate = getattr(self, name)
            if rate is not None and (not isinstance(rate, FlowRate) or rate.magnitude <= 0):
                raise ForwardValidationError(f"{name} must be a positive delivery rate")

    def inventory_problem(self, inventory: QuantityAmount) -> str | None:
        return self.utilisation_problem(inventory)

    def rate_problems(self, *, injected: FlowRate | None = None, withdrawn: FlowRate | None = None) -> tuple[str, ...]:
        found = []
        for label, value, limit in (("injection", injected, self.injection_rate),
                                    ("withdrawal", withdrawn, self.withdrawal_rate)):
            if value is None or limit is None:
                continue
            if value.over_hours(1).to(limit.volume_unit).exact > limit.over_hours(1).exact:
                found.append(f"{label} at {value.magnitude} {value.unit} exceeds {limit.magnitude} {limit.unit}")
        return tuple(found)
