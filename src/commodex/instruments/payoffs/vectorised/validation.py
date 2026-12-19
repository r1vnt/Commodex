from .dimensions import Axis, dimensions


def validate_shape(shape, axes, *, required=()):
    axes = dimensions(axes)
    if len(shape) != len(axes) or any(n <= 0 for n in shape):
        raise ValueError(f"Expected nonempty dimensions {axes}, got {shape}")
    for axis in required:
        if Axis(axis) not in axes:
            raise ValueError(f"Missing axis {axis}")
    return axes


def validate_result(result):
    from .arrays import PayoffArray
    if not isinstance(result, PayoffArray):
        raise TypeError("A vector kernel must return a PayoffArray")
    if result.flags.any():
        raise ValueError(f"Invalid payoff inputs or results: {result.diagnostics()}")
    return result
