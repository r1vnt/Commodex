"""Basis spread payoff ``P_local - P_benchmark`` (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("BasisSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class BasisSpreadPayoff(BaseSpreadPayoff):
    """Contractually defined local-versus-benchmark commodity basis differential."""

    local_price_key: str
    benchmark_price_key: str
    local_normalisation: LegNormalisationSpec | None = None
    benchmark_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "local_price_key", _text(self.local_price_key, "local_price_key"))
        object.__setattr__(self, "benchmark_price_key", _text(self.benchmark_price_key, "benchmark_price_key"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="local",
                price_key=self.local_price_key,
                coefficient=Decimal("1"),
                normalisation=self.local_normalisation,
                role="local",
            ),
            SpreadLegSpec(
                leg_id="benchmark",
                price_key=self.benchmark_price_key,
                coefficient=Decimal("-1"),
                normalisation=self.benchmark_normalisation,
                role="benchmark",
            ),
        )
