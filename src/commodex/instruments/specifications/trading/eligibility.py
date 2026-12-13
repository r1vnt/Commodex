"""Explicit permitted combinations, without assuming every duration fits every order."""

from dataclasses import dataclass

from .._common import _members
from .order_types import OrderType
from .time_in_force import TimeInForce


@dataclass(frozen=True, slots=True)
class OrderPermission:
    order_type: OrderType
    time_in_force: tuple[TimeInForce, ...]

    def __post_init__(self):
        object.__setattr__(self, "order_type", OrderType(self.order_type))
        durations = _members(self.time_in_force, TimeInForce)
        if not durations:
            raise ValueError("Specify at least one permitted time in force")
        object.__setattr__(self, "time_in_force", durations)
