"""Benchmark-plus-differential physical payoff delegating to Core Conventions ``apply_differentials`` (Section 18.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ....core.conventions.settlement.differential import (
    PriceDifferential,
    apply_differentials,
)
from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..types import PayoffDependency
from .base import BasePhysicalPayoff

__all__ = ("BenchmarkPlusDifferentialPayoff",)


@dataclass(frozen=True, kw_only=True)
class BenchmarkPlusDifferentialPayoff(BasePhysicalPayoff):
    """Physical payoff priced as ``P_adj = apply_differentials(P_benchmark, differentials)`` via Core Conventions."""

    benchmark_key: str
    differentials: tuple[PriceDifferential, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "benchmark_key", _text(self.benchmark_key, "benchmark_key"))
        ds = tuple(self.differentials)
        for d in ds:
            if not isinstance(d, PriceDifferential):
                raise TypeError("All differentials must be Core Conventions PriceDifferential instances")
        object.__setattr__(self, "differentials", ds)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.commodity_reference, self.benchmark_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:benchmark",
                dependency_kind="benchmark",
                target_reference=self.benchmark_key,
            ),
        )

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        bp, ok = resolve_linear_input(context, self.benchmark_key)
        if not ok or bp is None:
            return None, (self.benchmark_key,), ()
        bench_unit = self.price_unit or f"{self.currency}/{self.quantity_unit}"
        res = apply_differentials(
            bp,
            benchmark_unit=bench_unit,
            differentials=self.differentials,
            benchmark_id=self.benchmark_key,
        )
        return (
            res.physical_price,
            (),
            (
                "pricing_basis=benchmark_plus_differential",
                f"benchmark_price={format(bp.normalize(), 'f')}",
                f"adjusted_price={format(res.physical_price.normalize(), 'f')}",
                f"differentials_applied={len(res.applied)}",
            ),
        )
