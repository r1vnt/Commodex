"""Up-and-In barrier payoff activating following an eligible upper-barrier crossing (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .knock_in import KnockInBarrierPayoff
from .trigger_state import BarrierDirection

__all__ = ("UpAndInPayoff",)


@dataclass(frozen=True, kw_only=True)
class UpAndInPayoff(KnockInBarrierPayoff):
    """Activates ``underlying_payoff`` following an upper-barrier crossing."""

    direction: BarrierDirection = BarrierDirection.UP

    def __post_init__(self) -> None:
        object.__setattr__(self, "direction", BarrierDirection.UP)
        super().__post_init__()
