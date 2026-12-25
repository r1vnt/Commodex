"""The public futures interface.

On a listed contract (no holding needed)::

    future.required_observables(context)
    future.required_inputs(context)
    future.generate_lifecycle(context)

On a holding (an instrument alone has no direction or quantity, so it
cannot owe money)::

    holding.generate_settlements(context)
    holding.generate_cashflows(context)
    holding.generate_obligations(context)
    holding.generate_exposures(context)
    holding.generate_payoff()
    holding.generate_all(context)       # all of the above from one resolution

And the engine itself: ``resolve_future(future, context, inputs)``.

Each method takes optional ``inputs`` (``FuturesResolutionInputs``);
providers on the context fill what the inputs leave out.
"""

from __future__ import annotations

from ..resolution.engine import (
    FuturesResolutionInputs,
    resolve_accounts,
    resolve_future,
)
from .cashflows import (
    HoldingOutputs,
    generate_cashflows,
    generate_holding_outputs,
    generate_settlements,
    resolve_holding_future,
)
from .exposures import generate_exposures
from .lifecycle import FuturesLifecycleView, generate_lifecycle
from .obligations import generate_obligations
from .observables import ObservableNeed, required_inputs, required_observables
from .payoffs import holding_payoff

__all__ = [
    "FuturesLifecycleView",
    "FuturesResolutionInputs",
    "HoldingOutputs",
    "ObservableNeed",
    "generate_cashflows",
    "generate_exposures",
    "generate_holding_outputs",
    "generate_lifecycle",
    "generate_obligations",
    "generate_settlements",
    "holding_payoff",
    "required_inputs",
    "required_observables",
    "resolve_accounts",
    "resolve_future",
    "resolve_holding_future",
]
