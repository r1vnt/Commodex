from .arrays import PayoffArray
from .base import elementwise, paths, reduce_axis
from .dimensions import Axis
from .masks import Issue
from .vanilla import vanilla_payoff


def asian_payoff(price_paths, strike, quantity=1, *, weights=None, right="call"):
    """Fixed-strike arithmetic Asian on a complete supplied fixing grid."""
    import numpy as np
    prices = paths(price_paths)
    if weights is None:
        mean = reduce_axis(prices, Axis.TIME, np.mean)
    else:
        weighted = elementwise(prices, np.multiply, weights, nonnegative=(0,))
        exposures = elementwise(prices, lambda _, w: w, weights, nonnegative=(0,))
        total = reduce_axis(weighted, Axis.TIME, np.sum)
        denominator = reduce_axis(exposures, Axis.TIME, np.sum)
        flags = denominator.flags.copy()
        flags[denominator.values == 0] |= int(Issue.DOMAIN)
        denominator = PayoffArray._result(denominator.values, denominator.axes, flags)
        mean = elementwise(total, np.divide, denominator)
    return vanilla_payoff(mean, strike, quantity, right=right)
