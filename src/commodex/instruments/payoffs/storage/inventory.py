"""Immutable storage inventory state interoperable with shared ``PayoffState`` (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import PayoffState, _req_utc

__all__ = ("StorageInventoryState",)

_UTC = timezone.utc


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageInventoryState:
    """Immutable storage state carrying standing inventory, cumulative flows, losses, and cycles."""

    state_id: str = "storage_state"
    as_of: datetime = field(default_factory=lambda: datetime(2000, 1, 1, tzinfo=_UTC))
    step_index: int = 0
    inventory_level: Decimal = Decimal("0")
    cumulative_injected: Decimal = Decimal("0")
    cumulative_withdrawn: Decimal = Decimal("0")
    cumulative_losses: Decimal = Decimal("0")
    cumulative_fuel_in_kind: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_id", _text(self.state_id, "state_id"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        if isinstance(self.step_index, bool) or not isinstance(self.step_index, int) or self.step_index < 0:
            raise ValueError("step_index must be a non-negative integer")
        for attr in (
            "inventory_level",
            "cumulative_injected",
            "cumulative_withdrawn",
            "cumulative_losses",
            "cumulative_fuel_in_kind",
        ):
            val = _exact_decimal(getattr(self, attr), attr)
            if attr != "inventory_level" and val < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {val})")
            object.__setattr__(self, attr, val)

    @property
    def cumulative_throughput(self) -> Decimal:
        return self.cumulative_injected + self.cumulative_withdrawn

    def to_payoff_state(self) -> PayoffState:
        return PayoffState(
            state_id=self.state_id,
            as_of=self.as_of,
            step_index=self.step_index,
            inventory_level=self.inventory_level,
            cumulative_quantity=self.cumulative_throughput,
            values={
                "cumulative_injected": self.cumulative_injected,
                "cumulative_withdrawn": self.cumulative_withdrawn,
                "cumulative_losses": self.cumulative_losses,
                "cumulative_fuel_in_kind": self.cumulative_fuel_in_kind,
            },
        )

    @classmethod
    def from_payoff_state(cls, state: PayoffState) -> StorageInventoryState:
        if not isinstance(state, PayoffState):
            raise TypeError("state must be a PayoffState")
        return cls(
            state_id=state.state_id,
            as_of=state.as_of,
            step_index=state.step_index,
            inventory_level=state.inventory_level if state.inventory_level is not None else Decimal("0"),
            cumulative_injected=state.values.get("cumulative_injected", Decimal("0")),
            cumulative_withdrawn=state.values.get("cumulative_withdrawn", Decimal("0")),
            cumulative_losses=state.values.get("cumulative_losses", Decimal("0")),
            cumulative_fuel_in_kind=state.values.get("cumulative_fuel_in_kind", Decimal("0")),
        )
