from .base import elementwise


def linear_payoff(prices, strike=0, quantity=1):
    """Signed quantity implements long and short linear exposure."""
    return elementwise(prices, lambda s, k, q: q * (s - k), strike, quantity)
