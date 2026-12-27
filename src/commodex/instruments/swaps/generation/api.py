"""The public swaps interface.

On a swap (no trade needed)::

    swap.required_observables(context)
    swap.required_inputs(context)
    swap.generate_schedule(context)
    swap.generate_lifecycle(context)
    swap.generate_payoffs(context)

On a trade, because it maps payer and receiver roles to parties::

    trade.generate_cashflows(context)
    trade.generate_obligations(context)
    trade.generate_exposures(context, perspective=...)
    trade.generate_all(context, perspective=...)   # all three from one resolution

And the engine itself: ``resolve_swap(trade, context, inputs)``, which also
accepts a swap, a sector wrapper or a version history.

Every method takes optional ``inputs`` (``SwapResolutionInputs``); providers
on the context fill what the inputs leave out.
"""

from __future__ import annotations

from ..resolution.engine import SwapResolutionInputs, resolve_swap
from .cashflows import (
    TradeOutputs,
    generate_cashflows,
    generate_trade_outputs,
    perspective_role,
    resolve_trade,
)
from .exposures import generate_exposures
from .lifecycle import SwapLifecycleView, UpcomingEvent, generate_lifecycle
from .obligations import generate_obligations
from .observables import (
    ObservableNeed,
    SwapSchedule,
    generate_schedule,
    required_inputs,
    required_observables,
)
from .payoffs import SwapPayoffDefinition, average_key, generate_payoffs, observations

__all__ = [
    "ObservableNeed",
    "SwapLifecycleView",
    "SwapPayoffDefinition",
    "SwapResolutionInputs",
    "SwapSchedule",
    "TradeOutputs",
    "UpcomingEvent",
    "average_key",
    "generate_cashflows",
    "generate_exposures",
    "generate_lifecycle",
    "generate_obligations",
    "generate_payoffs",
    "generate_schedule",
    "generate_trade_outputs",
    "observations",
    "perspective_role",
    "required_inputs",
    "required_observables",
    "resolve_swap",
    "resolve_trade",
]
