"""Settlement obligations between the trade's parties: one per payable netting group."""

from __future__ import annotations

from ..resolution.engine import SwapResolutionInputs
from .cashflows import resolve_trade

__all__ = ["generate_obligations"]


def generate_obligations(trade, context, inputs: SwapResolutionInputs | None = None) -> tuple:
    """Core ``CashObligation`` records for every netting group payable at the cutoff."""
    return resolve_trade(trade, context, inputs).obligations
