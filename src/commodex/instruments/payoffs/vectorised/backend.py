"""Backend boundary for labelled payoff kernels, separate from scenario generation."""
from typing import Protocol, runtime_checkable

from ..numerical.array_backend import NumPyArrayBackend
from .arrays import PayoffArray
from .validation import validate_result


@runtime_checkable
class VectorisedBackend(Protocol):
    def evaluate(self, kernel, primary: PayoffArray, /, *args, **terms) -> PayoffArray: ...


class NumPyPayoffBackend(NumPyArrayBackend):
    """The numerical NumPy backend extended with named-axis kernel dispatch."""

    def evaluate(self, kernel, primary, /, *args, **terms):
        return kernel(primary, *args, **terms)


def evaluate_vectorised(kernel, primary, *args, backend=None, errors="mask", **terms):
    """Evaluate a kernel with explicit masking or strict rejection of invalid results."""
    from .dimensions import Axis
    if not isinstance(primary, PayoffArray) or Axis.SCENARIO not in primary.axes:
        raise ValueError("Supply a labelled primary array with a scenario axis")
    if errors not in ("mask", "raise"):
        raise ValueError("Expected mask or raise")
    executor = NumPyPayoffBackend() if backend is None else backend
    result = executor.evaluate(kernel, primary, *args, **terms)
    if not isinstance(result, PayoffArray) or Axis.SCENARIO not in result.axes:
        raise ValueError("Backend must preserve the scenario axis")
    for axis, length in zip(result.axes, result.shape, strict=True):
        if axis not in primary.axes or primary.shape[primary.axes.index(axis)] != length:
            raise ValueError(f"Backend changed dimension {axis}")
    return validate_result(result) if errors == "raise" else result
