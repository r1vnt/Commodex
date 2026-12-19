"""Daily swing payoff (DCQ min/max with ACQ cumulative bounds) (Section 20.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseSwingPayoff

__all__ = ("DailySwingPayoff",)


@dataclass(frozen=True, kw_only=True)
class DailySwingPayoff(BaseSwingPayoff):
    """Daily commodity swing contract with daily volume bounds ``[DCQ_min, DCQ_max]`` and global ``[ACQ_min, ACQ_max]``."""
