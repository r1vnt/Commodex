"""Location- and freight-adjusted physical commodity payoff (Section 18.1 & 18.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ....core.conventions.settlement.differential import (
    DifferentialCategory,
    PriceDifferential,
    apply_differentials,
)
from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import BasePhysicalPayoff

__all__ = ("LocationAdjustedPhysicalPayoff",)


@dataclass(frozen=True, kw_only=True)
class LocationAdjustedPhysicalPayoff(BasePhysicalPayoff):
    """Physical payoff applying explicit location and freight differentials via Core Conventions."""

    benchmark_key: str
    delivery_location: str
    location_differential: Decimal | None = Decimal("0")
    location_differential_key: str | None = None
    freight_differential: Decimal | None = Decimal("0")
    freight_differential_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "benchmark_key", _text(self.benchmark_key, "benchmark_key"))
        object.__setattr__(self, "delivery_location", _text(self.delivery_location, "delivery_location"))
        if self.location_differential is not None:
            object.__setattr__(
                self, "location_differential", _exact_decimal(self.location_differential, "location_differential")
            )
        if self.location_differential_key is not None:
            object.__setattr__(
                self,
                "location_differential_key",
                _text(self.location_differential_key, "location_differential_key"),
            )
        if self.freight_differential is not None:
            object.__setattr__(
                self, "freight_differential", _exact_decimal(self.freight_differential, "freight_differential")
            )
        if self.freight_differential_key is not None:
            object.__setattr__(
                self,
                "freight_differential_key",
                _text(self.freight_differential_key, "freight_differential_key"),
            )

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        missing: list[str] = []
        bp, ok_bp = resolve_linear_input(context, self.benchmark_key)
        if not ok_bp or bp is None:
            missing.append(self.benchmark_key)
        loc_d, ok_l = resolve_linear_input(
            context, self.location_differential_key, static_value=self.location_differential, is_parameter=True
        )
        if not ok_l or loc_d is None:
            missing.append(self.location_differential_key or "location_differential")
        frt_d, ok_f = resolve_linear_input(
            context, self.freight_differential_key, static_value=self.freight_differential, is_parameter=True
        )
        if not ok_f or frt_d is None:
            missing.append(self.freight_differential_key or "freight_differential")
        if missing or bp is None or loc_d is None or frt_d is None:
            return None, tuple(dict.fromkeys(missing)), ()

        unit = self.price_unit or f"{self.currency}/{self.quantity_unit}"
        diffs = (
            PriceDifferential.additive(DifferentialCategory.LOCATION, loc_d, unit=unit, name=self.delivery_location),
            PriceDifferential.additive(DifferentialCategory.FREIGHT, frt_d, unit=unit, name="freight"),
        )
        res = apply_differentials(bp, benchmark_unit=unit, differentials=diffs, benchmark_id=self.benchmark_key)
        return (
            res.physical_price,
            (),
            (
                f"delivery_location={self.delivery_location}",
                f"location_differential={format(loc_d.normalize(), 'f')}",
                f"freight_differential={format(frt_d.normalize(), 'f')}",
            ),
        )
