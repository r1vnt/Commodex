"""Immutable contractual execution state carried across sequential swing exercise decisions (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import PayoffState, _req_utc

__all__ = ("SwingExecutionState",)

_UTC = timezone.utc


@dataclass(frozen=True, slots=True, kw_only=True)
class SwingExecutionState:
    """Immutable swing state capturing prior exercises, cumulative volume, ramp anchor, and flex balances."""

    state_id: str = "swing_state"
    as_of: datetime = field(default_factory=lambda: datetime(2000, 1, 1, tzinfo=_UTC))
    step_index: int = 0
    cumulative_quantity: Decimal = Decimal("0")
    exercise_count: int = 0
    last_quantity: Decimal | None = None
    make_up_balance: Decimal = Decimal("0")
    carry_forward_balance: Decimal = Decimal("0")
    exercised_quantities: tuple[Decimal, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_id", _text(self.state_id, "state_id"))
        object.__setattr__(self, "as_of", _req_utc(self.as_of, "as_of"))
        if isinstance(self.step_index, bool) or not isinstance(self.step_index, int) or self.step_index < 0:
            raise ValueError("step_index must be a non-negative integer")
        cq = _exact_decimal(self.cumulative_quantity, "cumulative_quantity")
        if cq < Decimal("0"):
            raise ValueError("cumulative_quantity must be >= 0")
        object.__setattr__(self, "cumulative_quantity", cq)
        if isinstance(self.exercise_count, bool) or not isinstance(self.exercise_count, int) or self.exercise_count < 0:
            raise ValueError("exercise_count must be a non-negative integer")
        if self.last_quantity is not None:
            lq = _exact_decimal(self.last_quantity, "last_quantity")
            if lq < Decimal("0"):
                raise ValueError("last_quantity must be >= 0")
            object.__setattr__(self, "last_quantity", lq)
        mu = _exact_decimal(self.make_up_balance, "make_up_balance")
        cf = _exact_decimal(self.carry_forward_balance, "carry_forward_balance")
        if mu < Decimal("0") or cf < Decimal("0"):
            raise ValueError("make_up_balance and carry_forward_balance must be >= 0")
        object.__setattr__(self, "make_up_balance", mu)
        object.__setattr__(self, "carry_forward_balance", cf)
        object.__setattr__(
            self,
            "exercised_quantities",
            tuple(_exact_decimal(q, "exercised_quantity") for q in self.exercised_quantities),
        )

    def advance(
        self,
        *,
        quantity: Decimal,
        counted_as_exercise: bool = True,
        new_make_up_balance: Decimal | None = None,
        new_carry_forward_balance: Decimal | None = None,
        as_of: datetime | None = None,
    ) -> SwingExecutionState:
        """Pure state transition returning a new immutable :class:`SwingExecutionState` after step ``t``."""
        q = _exact_decimal(quantity, "quantity")
        if q < Decimal("0"):
            raise ValueError("Step quantity must be >= 0")
        return SwingExecutionState(
            state_id=f"{self.state_id}:step_{self.step_index + 1}",
            as_of=as_of if as_of is not None else self.as_of,
            step_index=self.step_index + 1,
            cumulative_quantity=self.cumulative_quantity + q,
            exercise_count=self.exercise_count + (1 if counted_as_exercise else 0),
            last_quantity=q,
            make_up_balance=self.make_up_balance if new_make_up_balance is None else new_make_up_balance,
            carry_forward_balance=(
                self.carry_forward_balance if new_carry_forward_balance is None else new_carry_forward_balance
            ),
            exercised_quantities=(*self.exercised_quantities, q),
        )

    def to_payoff_state(self) -> PayoffState:
        """Export this swing state into the shared immutable :class:`PayoffState`."""
        vals: dict[str, Any] = {
            "make_up_balance": self.make_up_balance,
            "carry_forward_balance": self.carry_forward_balance,
        }
        if self.last_quantity is not None:
            vals["last_quantity"] = self.last_quantity
        return PayoffState(
            state_id=self.state_id,
            as_of=self.as_of,
            step_index=self.step_index,
            cumulative_quantity=self.cumulative_quantity,
            exercise_count=self.exercise_count,
            values=vals,
        )

    @classmethod
    def from_payoff_state(cls, state: PayoffState) -> SwingExecutionState:
        """Reconstruct a :class:`SwingExecutionState` from a shared :class:`PayoffState`."""
        if not isinstance(state, PayoffState):
            raise TypeError("state must be a PayoffState")
        return cls(
            state_id=state.state_id,
            as_of=state.as_of,
            step_index=state.step_index,
            cumulative_quantity=state.cumulative_quantity if state.cumulative_quantity is not None else Decimal("0"),
            exercise_count=state.exercise_count,
            last_quantity=state.values.get("last_quantity"),
            make_up_balance=state.values.get("make_up_balance", Decimal("0")),
            carry_forward_balance=state.values.get("carry_forward_balance", Decimal("0")),
        )
