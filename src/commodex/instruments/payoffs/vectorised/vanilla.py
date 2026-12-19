from .base import elementwise


def vanilla_payoff(prices, strike, quantity=1, *, right="call"):
    import numpy as np
    sign = {"call": 1, "put": -1}.get(right)
    if sign is None:
        raise ValueError("Expected call or put")
    return elementwise(prices, lambda s, k, q: q * np.maximum(sign * (s - k), 0),
                       strike, quantity, nonnegative=(1,))


def call_payoff(prices, strike, quantity=1):
    return vanilla_payoff(prices, strike, quantity)


def put_payoff(prices, strike, quantity=1):
    return vanilla_payoff(prices, strike, quantity, right="put")
