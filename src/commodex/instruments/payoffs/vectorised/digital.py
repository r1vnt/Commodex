from .base import elementwise
from ..conditional.comparison import ComparisonOperator


def digital_payoff(prices, strike, payout=1, *, comparison="gt"):
    """Compare exactly at supplied binary64 precision, with no tolerance band."""
    import numpy as np
    op = {"gt": np.greater, "ge": np.greater_equal, "lt": np.less, "le": np.less_equal,
          "eq": np.equal, "ne": np.not_equal}[ComparisonOperator(comparison)]
    return elementwise(prices, lambda s, k, cash: np.where(op(s, k), cash, 0), strike, payout)
