"""Down-and-Out barrier payoff terminating following an eligible lower-barrier crossing (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .knock_out import KnockOutBarrierPayoff
from .trigger_state import BarrierDirection

__all__ = ("DownAndOutPayoff",)


@dataclass(frozen=True, kw_only=True)
class DownAndOutPayoff(KnockOutBarrierPayoff):
    """Terminates ``underlying_payoff`` following a lower-barrier crossing."""

    direction: BarrierDirection = BarrierDirection.DOWN

    def __post_init__(self) -> None:
        object.__setattr__(self, "direction", BarrierDirection.DOWN)
        super().__post_init__()
