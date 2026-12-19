"""Up-and-Out barrier payoff terminating following an eligible upper-barrier crossing (Section 11.1 & 11.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .knock_out import KnockOutBarrierPayoff
from .trigger_state import BarrierDirection

__all__ = ("UpAndOutPayoff",)


@dataclass(frozen=True, kw_only=True)
class UpAndOutPayoff(KnockOutBarrierPayoff):
    """Terminates ``underlying_payoff`` following an upper-barrier crossing."""

    direction: BarrierDirection = BarrierDirection.UP

    def __post_init__(self) -> None:
        object.__setattr__(self, "direction", BarrierDirection.UP)
        super().__post_init__()
