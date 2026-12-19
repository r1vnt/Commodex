"""IEEE 754 ``Float64Backend`` for analytical numerical calculations (Section 35.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .clipping import clip_value, positive_part
from .conversion import to_float64
from .overflow import check_magnitude_bounds
from .policies import ANALYTICAL_FLOAT64_POLICY, NumericalPolicy
from .rounding import round_float_explicit
from .safe_division import safe_divide
from .safe_logarithm import safe_ln
from .safe_power import safe_exp, safe_power, safe_sqrt
from .summation import neumaier_float_sum
from .types import MixedTypePolicy, NumericalBackendKind

__all__ = ("Float64Backend",)


@dataclass(frozen=True, slots=True)
class Float64Backend:
    """Analytical IEEE 754 float64 backend with explicit non-finite, overflow, underflow, and Neumaier sum checks."""

    policy: NumericalPolicy = ANALYTICAL_FLOAT64_POLICY

    @property
    def kind(self) -> NumericalBackendKind:
        return NumericalBackendKind.FLOAT64

    def _f(self, v: float | int | Decimal, name: str = "value") -> float:
        return to_float64(v, name=name)

    def _check(self, v: float, name: str) -> float:
        out = check_magnitude_bounds(
            v,
            max_magnitude=self.policy.max_magnitude,
            underflow_threshold=self.policy.underflow_threshold,
            overflow_policy=self.policy.overflow,
            underflow_policy=self.policy.underflow,
            name=name,
        )
        return float(out)

    def add(self, a: float | int | Decimal, b: float | int | Decimal) -> float:
        return self._check(self._f(a, "a") + self._f(b, "b"), "add")

    def sub(self, a: float | int | Decimal, b: float | int | Decimal) -> float:
        return self._check(self._f(a, "a") - self._f(b, "b"), "sub")

    def mul(self, a: float | int | Decimal, b: float | int | Decimal) -> float:
        return self._check(self._f(a, "a") * self._f(b, "b"), "mul")

    def div(self, a: float | int | Decimal, b: float | int | Decimal) -> float | None:
        res = safe_divide(
            self._f(a, "a"),
            self._f(b, "b"),
            zero_policy=self.policy.division_by_zero,
            mixed_policy=MixedTypePolicy.PROMOTE_TO_FLOAT64,
            overflow_policy=self.policy.overflow,
            underflow_policy=self.policy.underflow,
        )
        return None if res is None else float(res)

    def neg(self, a: float | int | Decimal) -> float:
        return -self._f(a, "a")

    def abs(self, a: float | int | Decimal) -> float:
        return abs(self._f(a, "a"))

    def sqrt(self, a: float | int | Decimal) -> float:
        return float(safe_sqrt(self._f(a, "a")))

    def log(self, a: float | int | Decimal) -> float:
        return float(safe_ln(self._f(a, "a")))

    def exp(self, a: float | int | Decimal) -> float:
        return float(
            safe_exp(
                self._f(a, "a"),
                overflow_policy=self.policy.overflow,
                underflow_policy=self.policy.underflow,
            )
        )

    def pow(self, base: float | int | Decimal, exponent: float | int | Decimal) -> float:
        return float(
            safe_power(
                self._f(base, "base"),
                self._f(exponent, "exponent"),
                mixed_policy=MixedTypePolicy.PROMOTE_TO_FLOAT64,
                overflow_policy=self.policy.overflow,
                underflow_policy=self.policy.underflow,
            )
        )

    def maximum(self, a: float | int | Decimal, b: float | int | Decimal) -> float:
        fa, fb = self._f(a, "a"), self._f(b, "b")
        return fa if fa >= fb else fb

    def minimum(self, a: float | int | Decimal, b: float | int | Decimal) -> float:
        fa, fb = self._f(a, "a"), self._f(b, "b")
        return fa if fa <= fb else fb

    def positive_part(self, a: float | int | Decimal) -> float:
        return positive_part(self._f(a, "a"))

    def clip(self, a: float | int | Decimal, lower: float | int | Decimal | None = None, upper: float | int | Decimal | None = None) -> float:
        return clip_value(
            self._f(a, "a"),
            lower=self._f(lower, "lower") if lower is not None else None,
            upper=self._f(upper, "upper") if upper is not None else None,
        )

    def sum(self, values: Sequence[float | int | Decimal]) -> float:
        return neumaier_float_sum(values)

    def round(self, a: float | int | Decimal, decimals: int) -> float:
        return round_float_explicit(self._f(a, "a"), decimals=decimals, rounding_mode=self.policy.rounding_mode)
