"""Kernel helpers. Each reduction explicitly removes exactly one named axis."""
from .arrays import PayoffArray, as_array
from .broadcasting import align
from .dimensions import Axis
from .masks import Issue


def elementwise(primary, function, *terms, nonnegative=()):
    import numpy as np
    array = as_array(primary)
    flags = array.flags.copy()
    args = []
    for i, term in enumerate(terms):
        value, issues = align(term, array)
        flags |= issues
        if i in nonnegative:
            flags |= np.where(value < 0, int(Issue.DOMAIN), 0).astype(np.uint8)
        args.append(value)
    with np.errstate(all="ignore"):
        values = function(array.values, *args)
    return PayoffArray._result(values, array.axes, flags)


def reduce_axis(array, axis, function):
    import numpy as np
    i = array.axes.index(Axis(axis))
    with np.errstate(all="ignore"):
        values = function(array.values, axis=i)
    return PayoffArray._result(values, array.axes[:i] + array.axes[i+1:],
                               np.bitwise_or.reduce(array.flags, axis=i))


def paths(values):
    result = as_array(values, (Axis.SCENARIO, Axis.TIME))
    if Axis.TIME not in result.axes:
        raise ValueError("Expected time axis")
    return result
