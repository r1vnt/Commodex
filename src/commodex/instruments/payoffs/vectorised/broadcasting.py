"""Only scalars or explicitly named subsets can broadcast onto an existing layout."""
from .arrays import PayoffArray


def align(parameter, target):
    import numpy as np
    if not isinstance(parameter, PayoffArray):
        if np.ndim(parameter) != 0:
            raise ValueError("Label every non-scalar parameter with PayoffArray axes")
        parameter = PayoffArray(parameter, ())
    if not set(parameter.axes).issubset(target.axes):
        raise ValueError(f"Parameter axes {parameter.axes} cannot broadcast onto {target.axes}")
    order = [parameter.axes.index(a) for a in target.axes if a in parameter.axes]
    shape = []
    for axis, n in zip(target.axes, target.shape, strict=True):
        if axis in parameter.axes and parameter.shape[parameter.axes.index(axis)] != n:
            raise ValueError(f"Length mismatch on {axis} axis")
        shape.append(n if axis in parameter.axes else 1)

    def expand(data):
        return np.broadcast_to(data.transpose(order).reshape(shape), target.shape)
    return expand(parameter.values), expand(parameter.flags)
