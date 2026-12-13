"""Transportation, pipeline, transmission, and terminal capacity specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import CapacityFirmness, CapacityType

__all__ = [
    "CapacityRightsSpecification",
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
class CapacityRightsSpecification:
    """Declarative pipeline, transmission, terminal, or transport capacity rights."""

    capacity_type: CapacityType | str
    reserved_capacity: Decimal
    capacity_unit: str
    firmness: CapacityFirmness | str = CapacityFirmness.FIRM
    entry_point_id: str | None = None
    exit_point_id: str | None = None
    network_operator_id: str | None = None
    min_flow_obligation: Decimal | None = None
    imbalance_tolerance_percentage: Decimal | None = None
    use_it_or_lose_it: bool = False
    tariff_convention_id: str | None = None
    operational_calendar_id: str | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "capacity_type", CapacityType(self.capacity_type))
        cap = _exact_decimal(self.reserved_capacity, "reserved_capacity", allow_zero=False)
        unit = _text(self.capacity_unit, "capacity_unit")
        parse_unit(unit)
        object.__setattr__(self, "reserved_capacity", cap)
        object.__setattr__(self, "capacity_unit", unit)
        object.__setattr__(self, "firmness", CapacityFirmness(self.firmness))

        entry = _opt_text(self.entry_point_id, "entry_point_id")
        exit_pt = _opt_text(self.exit_point_id, "exit_point_id")
        if entry is None and exit_pt is None:
            raise ValueError("CapacityRightsSpecification requires at least entry_point_id or exit_point_id")
        object.__setattr__(self, "entry_point_id", entry)
        object.__setattr__(self, "exit_point_id", exit_pt)
        object.__setattr__(self, "network_operator_id", _opt_text(self.network_operator_id, "network_operator_id"))

        if self.min_flow_obligation is not None:
            min_flow = _exact_decimal(self.min_flow_obligation, "min_flow_obligation")
            if min_flow > cap:
                raise ValueError("min_flow_obligation cannot exceed reserved_capacity")
            object.__setattr__(self, "min_flow_obligation", min_flow)
        if self.imbalance_tolerance_percentage is not None:
            tol = _exact_decimal(self.imbalance_tolerance_percentage, "imbalance_tolerance_percentage")
            if tol > 1:
                raise ValueError("imbalance_tolerance_percentage must be in [0, 1]")
            object.__setattr__(self, "imbalance_tolerance_percentage", tol)
        if type(self.use_it_or_lose_it) is not bool:
            raise TypeError("use_it_or_lose_it must be bool")
        object.__setattr__(self, "tariff_convention_id", _opt_text(self.tariff_convention_id, "tariff_convention_id"))
        object.__setattr__(
            self,
            "operational_calendar_id",
            _opt_text(self.operational_calendar_id, "operational_calendar_id"),
        )
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
