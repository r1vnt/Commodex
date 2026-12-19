from .arrays import as_array
from .base import elementwise, reduce_axis
from .dimensions import Axis


def basket_payoff(prices, weights):
    """Signed arithmetic basket. Weights are contractual and never renormalised."""
    import numpy as np
    array = as_array(prices, (Axis.SCENARIO, Axis.UNDERLYING))
    return reduce_axis(elementwise(array, np.multiply, weights), Axis.UNDERLYING, np.sum)
