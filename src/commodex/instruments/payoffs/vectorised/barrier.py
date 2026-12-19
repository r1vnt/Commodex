from ..barrier.trigger_state import BarrierDirection
from .base import paths, reduce_axis
from .conditional import conditional_payoff
from .digital import digital_payoff
from .dimensions import Axis
from .vanilla import vanilla_payoff


def barrier_payoff(price_paths, strike, barrier, quantity=1, *, direction="up", knock="out",
                   inclusive=True, right="call", rebate=0):
    """Discrete monitoring on supplied dates, including terminal. Rebate is paid if inactive."""
    import numpy as np
    if knock not in ("in", "out") or type(inclusive) is not bool:
        raise ValueError("Specify knock in/out and a boolean inclusive flag")
    prices = paths(price_paths)
    up = BarrierDirection(direction) == BarrierDirection.UP
    comparison = ("ge" if inclusive else "gt") if up else ("le" if inclusive else "lt")
    hit = reduce_axis(digital_payoff(prices, barrier, comparison=comparison), Axis.TIME, np.max)
    intrinsic = vanilla_payoff(prices.select(Axis.TIME, -1), strike, quantity, right=right)
    if knock == "in":
        return conditional_payoff(hit, intrinsic, rebate)
    return conditional_payoff(hit, rebate, intrinsic)
