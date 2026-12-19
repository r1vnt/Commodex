"""Vectorised array backend (pure-Python + optional NumPy) and custom/accelerated backend registry (Section 35.2)."""

from __future__ import annotations

import importlib.util
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ...specifications.identifiers import _text
from .decimal_backend import DecimalBackend
from .float_backend import Float64Backend
from .policies import VECTOR_ARRAY_POLICY, NumericalPolicy
from .types import NumericalBackendKind, NumericalBackendProtocol

__all__ = (
    "HAS_NUMPY",
    "VectorArrayBackend",
    "NumPyArrayBackend",
    "NumericalBackendRegistry",
    "DEFAULT_BACKEND_REGISTRY",
)

HAS_NUMPY: bool = importlib.util.find_spec("numpy") is not None


def _broadcast_pair(a: Any, b: Any) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    a_seq = isinstance(a, Sequence) and not isinstance(a, (str, bytes))
    b_seq = isinstance(b, Sequence) and not isinstance(b, (str, bytes))
    if a_seq and b_seq:
        if len(a) != len(b):
            raise ValueError(f"Array length mismatch: {len(a)} != {len(b)}")
        return tuple(a), tuple(b)
    if a_seq:
        return tuple(a), tuple(b for _ in a)
    if b_seq:
        return tuple(a for _ in b), tuple(b)
    return (a,), (b,)


@dataclass(frozen=True, slots=True)
class VectorArrayBackend:
    """Zero-dependency vectorised backend delegating element-wise to ``Float64Backend`` or ``DecimalBackend``."""

    scalar_backend: NumericalBackendProtocol = Float64Backend(policy=VECTOR_ARRAY_POLICY)

    @property
    def kind(self) -> NumericalBackendKind:
        return NumericalBackendKind.VECTOR_PYTHON

    def _seq(self, x: Any) -> tuple[Any, ...]:
        if isinstance(x, Sequence) and not isinstance(x, (str, bytes)):
            return tuple(x)
        return (x,)

    def add(self, a: Any, b: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(a, b)
        return tuple(self.scalar_backend.add(x, y) for x, y in zip(xs, ys, strict=True))

    def sub(self, a: Any, b: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(a, b)
        return tuple(self.scalar_backend.sub(x, y) for x, y in zip(xs, ys, strict=True))

    def mul(self, a: Any, b: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(a, b)
        return tuple(self.scalar_backend.mul(x, y) for x, y in zip(xs, ys, strict=True))

    def div(self, a: Any, b: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(a, b)
        return tuple(self.scalar_backend.div(x, y) for x, y in zip(xs, ys, strict=True))

    def neg(self, a: Any) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.neg(x) for x in self._seq(a))

    def abs(self, a: Any) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.abs(x) for x in self._seq(a))

    def sqrt(self, a: Any) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.sqrt(x) for x in self._seq(a))

    def log(self, a: Any) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.log(x) for x in self._seq(a))

    def exp(self, a: Any) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.exp(x) for x in self._seq(a))

    def pow(self, base: Any, exponent: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(base, exponent)
        return tuple(self.scalar_backend.pow(x, y) for x, y in zip(xs, ys, strict=True))

    def maximum(self, a: Any, b: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(a, b)
        return tuple(self.scalar_backend.maximum(x, y) for x, y in zip(xs, ys, strict=True))

    def minimum(self, a: Any, b: Any) -> tuple[Any, ...]:
        xs, ys = _broadcast_pair(a, b)
        return tuple(self.scalar_backend.minimum(x, y) for x, y in zip(xs, ys, strict=True))

    def positive_part(self, a: Any) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.positive_part(x) for x in self._seq(a))

    def clip(self, a: Any, lower: Any = None, upper: Any = None) -> tuple[Any, ...]:
        return tuple(self.scalar_backend.clip(x, lower=lower, upper=upper) for x in self._seq(a))

    def sum(self, values: Sequence[Any]) -> Any:
        return self.scalar_backend.sum(values)


class NumPyArrayBackend:
    """Optional NumPy array backend for large Monte Carlo / scenario workloads (Section 35.2)."""

    def __init__(self, policy: NumericalPolicy = VECTOR_ARRAY_POLICY) -> None:
        if not HAS_NUMPY:
            raise ImportError(
                "NumPy is not installed; install numpy to use NumPyArrayBackend or use VectorArrayBackend"
            )
        import numpy as np  # pragma: no cover - optional dependency

        self._np = np
        self.policy = policy

    @property
    def kind(self) -> NumericalBackendKind:  # pragma: no cover
        return NumericalBackendKind.NUMPY

    def add(self, a: Any, b: Any) -> Any:  # pragma: no cover
        return self._np.add(self._np.asarray(a, dtype=self._np.float64), self._np.asarray(b, dtype=self._np.float64))

    def sub(self, a: Any, b: Any) -> Any:  # pragma: no cover
        return self._np.subtract(self._np.asarray(a, dtype=self._np.float64), self._np.asarray(b, dtype=self._np.float64))

    def mul(self, a: Any, b: Any) -> Any:  # pragma: no cover
        return self._np.multiply(self._np.asarray(a, dtype=self._np.float64), self._np.asarray(b, dtype=self._np.float64))

    def positive_part(self, a: Any) -> Any:  # pragma: no cover
        arr = self._np.asarray(a, dtype=self._np.float64)
        return self._np.maximum(arr, 0.0)

    def sum(self, values: Sequence[Any]) -> Any:  # pragma: no cover
        return float(self._np.sum(self._np.asarray(values, dtype=self._np.float64)))


class NumericalBackendRegistry:
    """Registry allowing built-in, optional accelerated (JAX/Numba/CuPy), and custom user backends."""

    def __init__(self) -> None:
        self._backends: dict[str, NumericalBackendProtocol] = {
            "decimal": DecimalBackend(),
            "float64": Float64Backend(),
            "vector_python": VectorArrayBackend(),
            "vector_decimal": VectorArrayBackend(scalar_backend=DecimalBackend()),
        }

    def register(self, name: str, backend: NumericalBackendProtocol, *, overwrite: bool = False) -> None:
        key = _text(name, "name").lower()
        if key in self._backends and not overwrite:
            raise ValueError(f"Numerical backend {key!r} is already registered")
        self._backends[key] = backend

    def get(self, name: str) -> NumericalBackendProtocol:
        key = _text(name, "name").lower()
        if key not in self._backends:
            raise KeyError(f"Numerical backend {key!r} is not registered")
        return self._backends[key]

    def list_backends(self) -> tuple[str, ...]:
        return tuple(sorted(self._backends.keys()))


DEFAULT_BACKEND_REGISTRY = NumericalBackendRegistry()
