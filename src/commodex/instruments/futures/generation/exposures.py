"""Contractual exposure of a holding: open contracts and deliveries still owed."""

from __future__ import annotations

from ..base import FuturesHolding
from ..exposure.contracts import FuturesExposure
from ..resolution.engine import FuturesResolutionInputs
from .cashflows import resolve_holding_future

__all__ = ["generate_exposures"]


def generate_exposures(holding: FuturesHolding, context, inputs: FuturesResolutionInputs | None = None
                       ) -> tuple[FuturesExposure, ...]:
    """Position exposure while contracts are open, and delivery obligations that outlive them."""
    return resolve_holding_future(holding, context, inputs).exposures
