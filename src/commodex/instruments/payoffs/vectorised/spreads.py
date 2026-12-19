from .base import elementwise
from .vanilla import vanilla_payoff


def spread_payoff(first, second, strike=0, quantity=1, *, ratio=1, right=None):
    spread = elementwise(first, lambda a, b, r: a - r*b, second, ratio)
    if right is not None:
        return vanilla_payoff(spread, strike, quantity, right=right)
    from .linear import linear_payoff
    return linear_payoff(spread, strike, quantity)
