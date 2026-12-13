"""Physical and energy storage capacity, injection, and withdrawal specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import StorageFacilityType

__all__ = [
    "StorageRightsSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str, *, allow_zero: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    if dec < 0 or (not allow_zero and dec == 0):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'strictly positive'}")
    return dec


@dataclass(frozen=True, slots=True)
class StorageRightsSpecification:
    """Declarative storage capacity, injection capacity, and withdrawal capacity terms."""

    facility_id: str
    storage_capacity: Decimal
    capacity_unit: str
    facility_type: StorageFacilityType | str = StorageFacilityType.UNDERGROUND_GAS
    injection_capacity: Decimal | None = None
    withdrawal_capacity: Decimal | None = None
    rate_unit: str | None = None
    min_inventory: Decimal = Decimal("0")
    max_inventory: Decimal | None = None
    cushion_quantity: Decimal | None = None
    injection_loss_percentage: Decimal = Decimal("0")
    withdrawal_loss_percentage: Decimal = Decimal("0")
    ratchet_curve_convention_id: str | None = None
    storage_calendar_id: str | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        cap = _exact_decimal(self.storage_capacity, "storage_capacity", allow_zero=False)
        cap_unit = _text(self.capacity_unit, "capacity_unit")
        parse_unit(cap_unit)
        object.__setattr__(self, "storage_capacity", cap)
        object.__setattr__(self, "capacity_unit", cap_unit)
        object.__setattr__(self, "facility_type", StorageFacilityType(self.facility_type))

        inj = _exact_decimal(self.injection_capacity, "injection_capacity", allow_zero=False) if self.injection_capacity is not None else None
        wdr = _exact_decimal(self.withdrawal_capacity, "withdrawal_capacity", allow_zero=False) if self.withdrawal_capacity is not None else None
        r_unit = _opt_text(self.rate_unit, "rate_unit")
        if r_unit is not None:
            parse_unit(r_unit)
        if (inj is not None or wdr is not None) and r_unit is None:
            raise ValueError("rate_unit is required when injection_capacity or withdrawal_capacity is specified")

        min_inv = _exact_decimal(self.min_inventory, "min_inventory")
        max_inv = _exact_decimal(self.max_inventory, "max_inventory") if self.max_inventory is not None else cap
        if min_inv > max_inv:
            raise ValueError("min_inventory cannot exceed max_inventory")
        if max_inv > cap:
            raise ValueError("max_inventory cannot exceed storage_capacity")

        cushion = _exact_decimal(self.cushion_quantity, "cushion_quantity") if self.cushion_quantity is not None else None
        inj_loss = _exact_decimal(self.injection_loss_percentage, "injection_loss_percentage")
        wdr_loss = _exact_decimal(self.withdrawal_loss_percentage, "withdrawal_loss_percentage")
        if inj_loss >= 1 or wdr_loss >= 1:
            raise ValueError("injection_loss_percentage and withdrawal_loss_percentage must be in [0, 1)")

        object.__setattr__(self, "injection_capacity", inj)
        object.__setattr__(self, "withdrawal_capacity", wdr)
        object.__setattr__(self, "rate_unit", r_unit)
        object.__setattr__(self, "min_inventory", min_inv)
        object.__setattr__(self, "max_inventory", max_inv)
        object.__setattr__(self, "cushion_quantity", cushion)
        object.__setattr__(self, "injection_loss_percentage", inj_loss)
        object.__setattr__(self, "withdrawal_loss_percentage", wdr_loss)
        object.__setattr__(
            self,
            "ratchet_curve_convention_id",
            _opt_text(self.ratchet_curve_convention_id, "ratchet_curve_convention_id"),
        )
        object.__setattr__(self, "storage_calendar_id", _opt_text(self.storage_calendar_id, "storage_calendar_id"))
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
