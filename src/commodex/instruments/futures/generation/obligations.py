"""Delivery obligations of a holding, as Lifecycle records at the evaluated time."""

from __future__ import annotations

from ...lifecycle.delivery.types import DeliveryObligationState
from ..base import FuturesHolding
from ..resolution.engine import FuturesResolutionInputs
from .cashflows import resolve_holding_future

__all__ = ["generate_obligations"]


def generate_obligations(holding: FuturesHolding, context, inputs: FuturesResolutionInputs | None = None
                         ) -> tuple[DeliveryObligationState, ...]:
    """The account's delivery obligations in the holding's contract, each as it stood at the evaluated time."""
    return resolve_holding_future(holding, context, inputs).obligations
