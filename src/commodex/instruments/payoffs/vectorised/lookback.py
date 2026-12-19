from .base import paths, reduce_axis
from .dimensions import Axis
from .vanilla import vanilla_payoff


def lookback_payoff(price_paths, strike=None, quantity=1, *, right="call"):
    """Discrete lookback. Omitting strike selects a floating strike."""
    import numpy as np
    prices = paths(price_paths)
    maximum = (right == "call") == (strike is not None)
    extreme = reduce_axis(prices, Axis.TIME, np.max if maximum else np.min)
    if strike is None:
        return vanilla_payoff(prices.select(Axis.TIME, -1), extreme, quantity, right=right)
    return vanilla_payoff(extreme, strike, quantity, right=right)
