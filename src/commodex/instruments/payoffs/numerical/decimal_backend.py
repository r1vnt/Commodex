"""Exact contractual ``DecimalBackend`` reference implementation (Section 35.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .clipping import clip_value, positive_part
from .conversion import to_exact_decimal
from .policies import CONTRACTUAL_DECIMAL_POLICY, NumericalPolicy
from .precision import decimal_context
from .rounding import round_decimal_explicit
from .safe_division import safe_divide
from .safe_logarithm import safe_ln
from .safe_power import safe_exp, safe_power, safe_sqrt
from .summation import exact_decimal_sum
from .types import NumericalBackendKind

__all__ = ("DecimalBackend",)


@dataclass(frozen=True, slots=True)
class DecimalBackend:
    """Exact arbitrary-precision ``Decimal`` reference backend for contractual monetary payoffs."""

    policy: NumericalPolicy = CONTRACTUAL_DECIMAL_POLICY

    @property
    def kind(self) -> NumericalBackendKind:
        return NumericalBackendKind.DECIMAL

    def _d(self, v: Decimal | int | str, name: str = "value") -> Decimal:
        return to_exact_decimal(v, allow_float=False, name=name)

    def add(self, a: Decimal | int, b: Decimal | int) -> Decimal:
        with decimal_context(precision=self.policy.decimal_precision, rounding_mode=self.policy.rounding_mode):
            return self._d(a, "a") + self._d(b, "b")

    def sub(self, a: Decimal | int, b: Decimal | int) -> Decimal:
        with decimal_context(precision=self.policy.decimal_precision, rounding_mode=self.policy.rounding_mode):
            return self._d(a, "a") - self._d(b, "b")

    def mul(self, a: Decimal | int, b: Decimal | int) -> Decimal:
        with decimal_context(precision=self.policy.decimal_precision, rounding_mode=self.policy.rounding_mode):
            return self._d(a, "a") * self._d(b, "b")

    def div(self, a: Decimal | int, b: Decimal | int) -> Decimal | None:
        res = safe_divide(
            self._d(a, "a"),
            self._d(b, "b"),
            zero_policy=self.policy.division_by_zero,
            mixed_policy=self.policy.mixed_types,
            precision=self.policy.decimal_precision,
            overflow_policy=self.policy.overflow,
            underflow_policy=self.policy.underflow,
        )
        assert res is None or isinstance(res, Decimal)
        return res

    def neg(self, a: Decimal | int) -> Decimal:
        return -self._d(a, "a")

    def abs(self, a: Decimal | int) -> Decimal:
        return abs(self._d(a, "a"))

    def sqrt(self, a: Decimal | int) -> Decimal:
        res = safe_sqrt(self._d(a, "a"), precision=self.policy.decimal_precision)
        assert isinstance(res, Decimal)
        return res

    def log(self, a: Decimal | int) -> Decimal:
        res = safe_ln(self._d(a, "a"), precision=self.policy.decimal_precision)
        assert isinstance(res, Decimal)
        return res

    def exp(self, a: Decimal | int) -> Decimal:
        res = safe_exp(
            self._d(a, "a"),
            precision=self.policy.decimal_precision,
            overflow_policy=self.policy.overflow,
            underflow_policy=self.policy.underflow,
        )
        assert isinstance(res, Decimal)
        return res

    def pow(self, base: Decimal | int, exponent: Decimal | int) -> Decimal:
        res = safe_power(
            self._d(base, "base"),
            self._d(exponent, "exponent"),
            mixed_policy=self.policy.mixed_types,
            precision=self.policy.decimal_precision,
            overflow_policy=self.policy.overflow,
            underflow_policy=self.policy.underflow,
        )
        assert isinstance(res, Decimal)
        return res

    def maximum(self, a: Decimal | int, b: Decimal | int) -> Decimal:
        da, db = self._d(a, "a"), self._d(b, "b")
        return da if da >= db else db

    def minimum(self, a: Decimal | int, b: Decimal | int) -> Decimal:
        da, db = self._d(a, "a"), self._d(b, "b")
        return da if da <= db else db

    def positive_part(self, a: Decimal | int) -> Decimal:
        return positive_part(self._d(a, "a"))

    def clip(self, a: Decimal | int, lower: Decimal | int | None = None, upper: Decimal | int | None = None) -> Decimal:
        return clip_value(
            self._d(a, "a"),
            lower=self._d(lower, "lower") if lower is not None else None,
            upper=self._d(upper, "upper") if upper is not None else None,
        )

    def sum(self, values: Sequence[Decimal | int]) -> Decimal:
        return exact_decimal_sum(values)

    def round(self, a: Decimal | int, decimals: int) -> Decimal:
        return round_decimal_explicit(self._d(a, "a"), decimals=decimals, rounding_mode=self.policy.rounding_mode)
