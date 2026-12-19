from .arrays import PayoffArray, as_array
from .broadcasting import align
from .masks import Issue


def conditional_payoff(condition, when_true, when_false):
    """Select only the active branch, preserving missing conditions."""
    import numpy as np
    gate = as_array(condition)
    a, af = align(when_true, gate)
    b, bf = align(when_false, gate)
    valid = (gate.values == 1) | (gate.values == 0)
    flags = gate.flags | np.where(gate.values == 1, af, bf)
    flags[~valid & (gate.flags == 0)] |= int(Issue.DOMAIN)
    return PayoffArray._result(np.where(gate.values == 1, a, b), gate.axes, flags)
