"""Contractual exposures of one side of the trade: volumes, fixings, currency and credit.

Exposure has a side, so name it: a role or one of the trade's party ids.
Nothing here is a sensitivity or a value.
"""

from __future__ import annotations

from ..exceptions import SwapValidationError
from ..resolution.engine import SwapResolutionInputs
from .cashflows import resolve_trade

__all__ = ["generate_exposures"]


def generate_exposures(trade, context, inputs: SwapResolutionInputs | None = None, *, perspective=None) -> tuple:
    """Exposure records from ``perspective``'s side (a role or party id; defaults to ``inputs.perspective``)."""
    if perspective is None and (inputs is None or inputs.perspective is None):
        raise SwapValidationError("Exposures are reported from one side: name a role or party id as perspective")
    return resolve_trade(trade, context, inputs, perspective=perspective).exposures
