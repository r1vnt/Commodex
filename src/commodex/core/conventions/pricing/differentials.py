"""Benchmark-plus-differential contractual pricing rules."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ..enums import RoundingMode
from ..settlement.differential import (
    AppliedDifferential,
    DifferentialCategory,
    DifferentialMode,
    DifferentialPricingResult,
    PriceDifferential,
    apply_differentials,
)

__all__ = [
    "AppliedDifferential",
    "BenchmarkDifferentialRule",
    "DifferentialCategory",
    "DifferentialMode",
    "DifferentialPricingResult",
    "PriceDifferential",
    "evaluate_benchmark_differential_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class BenchmarkDifferentialRule:
    """Contractual benchmark-plus-differential pricing specification."""

    benchmark_id: str
    benchmark_unit: str
    differentials: Iterable[PriceDifferential]
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "benchmark_unit", _text(self.benchmark_unit, "benchmark_unit"))
        diff_tuple = tuple(self.differentials)
        if not diff_tuple:
            raise ValueError("BenchmarkDifferentialRule requires at least one PriceDifferential")
        if not all(isinstance(d, PriceDifferential) for d in diff_tuple):
            raise TypeError("differentials must contain PriceDifferential instances")
        object.__setattr__(self, "differentials", diff_tuple)
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")


def evaluate_benchmark_differential_price(
    rule: BenchmarkDifferentialRule,
    benchmark_price: Decimal | int,
) -> DifferentialPricingResult:
    """Evaluate a benchmark-plus-differential pricing rule."""
    if not isinstance(rule, BenchmarkDifferentialRule):
        raise TypeError("rule must be a BenchmarkDifferentialRule")
    return apply_differentials(
        benchmark_price,
        benchmark_unit=rule.benchmark_unit,
        differentials=rule.differentials,
        rounding_mode=rule.rounding_mode,
        decimal_places=rule.decimal_places,
        benchmark_id=rule.benchmark_id,
    )
