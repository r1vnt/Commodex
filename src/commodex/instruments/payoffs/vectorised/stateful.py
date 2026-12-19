"""Scenario-local accumulation. Only time is sequential, with no cross-path reductions."""
from .arrays import PayoffArray
from .base import paths
from .broadcasting import align
from .dimensions import Axis
from .masks import Issue


def accumulate_state(increments, *, initial=0, floor=None, cap=None):
    """Return final balances after clipping each signed increment to contractual limits.

    Bounds and starting state can vary by scenario and instrument, but not by time.
    Missing increments and intermediate overflow invalidate the affected state.
    """
    import numpy as np
    series = paths(increments)
    first = series.select(Axis.TIME, 0)
    start, issues = align(initial, first)
    state, flags = start.copy(), issues.copy()
    low, high = -np.inf, np.inf
    if floor is not None:
        low, issues = align(floor, first)
        flags |= issues
    if cap is not None:
        high, issues = align(cap, first)
        flags |= issues
    flags[(state < low) | (state > high) | (low > high)] |= int(Issue.DOMAIN)
    position = series.axes.index(Axis.TIME)
    with np.errstate(over="ignore", invalid="ignore"):
        for delta, missing in zip(np.moveaxis(series.values, position, 0),
                                  np.moveaxis(series.flags, position, 0), strict=True):
            flags |= missing
            state += delta
            flags[~np.isfinite(state) & (flags == 0)] |= int(Issue.OVERFLOW)
            np.clip(state, low, high, out=state)
    return PayoffArray._result(state, first.axes, flags)


def stateful_payoff(increments, *, initial=0, floor=None, cap=None, strike=0, quantity=1):
    """Linear terminal payoff on the accumulated contractual balance."""
    from .linear import linear_payoff
    state = accumulate_state(increments, initial=initial, floor=floor, cap=cap)
    return linear_payoff(state, strike, quantity)
