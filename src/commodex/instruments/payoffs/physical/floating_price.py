"""Floating-price physical commodity payoff linked to a market benchmark or assessment (Section 18.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..types import PayoffDependency
from .base import BasePhysicalPayoff

__all__ = ("FloatingPricePhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class FloatingPricePhysicalPayoff(BasePhysicalPayoff):
    """Physical commodity purchase or sale priced off a floating benchmark observable."""

    benchmark_key: str

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "benchmark_key", _text(self.benchmark_key, "benchmark_key"))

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
        p, ok = resolve_linear_input(context, self.benchmark_key)
        if not ok or p is None:
            return None, (self.benchmark_key,), ()
        return p, (), ("pricing_basis=floating", f"unit_price={format(p.normalize(), 'f')}")
