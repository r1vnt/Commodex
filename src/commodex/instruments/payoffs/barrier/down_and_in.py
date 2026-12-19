"""Down-and-In barrier payoff activating following an eligible lower-barrier crossing (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .knock_in import KnockInBarrierPayoff
from .trigger_state import BarrierDirection

__all__ = ("DownAndInPayoff",)


@dataclass(frozen=True, kw_only=True)
class DownAndInPayoff(KnockInBarrierPayoff):
    """Activates ``underlying_payoff`` following a lower-barrier crossing."""

    direction: BarrierDirection = BarrierDirection.DOWN

    def __post_init__(self) -> None:
        object.__setattr__(self, "direction", BarrierDirection.DOWN)
        super().__post_init__()
