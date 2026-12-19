"""Analytical binary64 payoff kernels on supplied scenarios.

Use PayoffArray to label axes. Primary raw terminal arrays default to (scenario,)
and paths to (scenario, time). All non-scalar parameters require labels.
Missing masks are True for unavailable data. Invalid cells return NaN and flags.
Use Decimal scalar evaluation for exact contractual decisions. These kernels
compare binary64 inputs without an epsilon and do not simulate prices or exercise.
"""
from .arrays import PayoffArray, as_array
from .asian import asian_payoff
from .backend import NumPyPayoffBackend, VectorisedBackend, evaluate_vectorised
from .barrier import barrier_payoff
from .baskets import basket_payoff
from .chunking import ScenarioChunk, iter_vectorised
from .composite import composite_payoff
from .conditional import conditional_payoff
from .digital import digital_payoff
from .dimensions import Axis
from .linear import linear_payoff
from .lookback import lookback_payoff
from .masks import Issue
from .spreads import spread_payoff
from .stateful import accumulate_state, stateful_payoff
from .vanilla import call_payoff, put_payoff, vanilla_payoff

__all__ = (
    "PayoffArray", "as_array", "Axis", "Issue", "NumPyPayoffBackend", "VectorisedBackend",
    "evaluate_vectorised", "ScenarioChunk", "iter_vectorised", "linear_payoff",
    "vanilla_payoff", "call_payoff", "put_payoff", "asian_payoff", "digital_payoff",
    "barrier_payoff", "lookback_payoff", "spread_payoff", "basket_payoff",
    "conditional_payoff", "accumulate_state", "stateful_payoff", "composite_payoff",
)
