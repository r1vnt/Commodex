from .arrays import as_array
from .base import elementwise, reduce_axis
from .dimensions import Axis


def composite_payoff(legs, multipliers=1):
    """Sum compatible signed legs after any required unit or currency conversion."""
    import numpy as np
    values = as_array(legs, (Axis.SCENARIO, Axis.LEG))
    return reduce_axis(elementwise(values, np.multiply, multipliers), Axis.LEG, np.sum)
