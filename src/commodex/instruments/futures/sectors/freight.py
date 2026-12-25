"""Freight futures: route averages on a day or tonne basis, settled on the average.

A freight contract settles in cash against the average of a route
assessment (or a weighted basket of routes) over the contract period. The
basis, per day (time charter) or per tonne (voyage), is read from the
quotation unit. Routes and weights are configuration supplied by the user.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ..enums import ContractVariant, FinalPriceSource
from ..exceptions import InvalidFuturesQuantityError
from ..settlement.final import FinalPrice, final_from_average
from ..types import exact_decimal
from .common import SectorContract, text, unit_factor

__all__ = ["FreightBasis", "FreightFuture", "RouteWeight"]


class FreightBasis(StrEnum):
    DAY = "day"  # time charter, currency per day
    TONNE = "tonne"  # voyage, currency per tonne


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteWeight:
    route_id: str
    weight: Decimal = Decimal(1)

    def __post_init__(self):
        object.__setattr__(self, "route_id", text(self.route_id, "route_id"))
        object.__setattr__(self, "weight", exact_decimal(self.weight, "weight", positive=True, allow_zero=False))


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightFuture(SectorContract):
    """Freight: a route (or weighted routes) averaged over the period, per day or per tonne."""

    sector: ClassVar[str] = "freight"

    routes: tuple[RouteWeight, ...]
    route_source: str = ""

    def _check(self) -> None:
        self._require_cash("Freight settlement")
        self._require_final_price("A freight contract", FinalPriceSource.PERIOD_AVERAGE)
        if self.contract.variant(ContractVariant.AVERAGE_PRICE) is None:
            self._fail("average settlement needs averaging rules")
        routes = tuple(self.routes)
        if not routes:
            self._fail("a freight contract names at least one route")
        if len({r.route_id for r in routes}) != len(routes):
            self._fail("each route appears once")
        if sum((r.weight for r in routes), Decimal(0)) != 1:
            self._fail("route weights add up to exactly 1")
        if len(routes) > 1 and not self.route_source.strip():
            self._fail("a route basket names its source")
        object.__setattr__(self, "routes", routes)
        _ = self.basis  # per day or per tonne, never another unit

    @property
    def basis(self) -> FreightBasis:
        unit = self.contract.economics.quote_quantity_unit
        if unit in ("day", "d"):
            return FreightBasis.DAY
        try:
            unit_factor(unit, "t")
        except InvalidFuturesQuantityError:
            self._fail(f"freight is quoted per day or per tonne, not per {unit}")
        return FreightBasis.TONNE

    def daily_index(self, assessments: Mapping[date, Mapping[str, object]]) -> dict[date, Decimal | None]:
        """The weighted route value for each day; ``None`` when any route is missing that day."""
        result = {}
        for day, values in sorted(assessments.items()):
            if any(r.route_id not in values for r in self.routes):
                result[day] = None
                continue
            result[day] = sum((r.weight * exact_decimal(values[r.route_id], r.route_id) for r in self.routes),
                              Decimal(0))
        return result

    def final_price(self, assessments: Mapping[date, Mapping[str, object]], *, published_at: datetime,
                    received_at: datetime, calendar=None) -> FinalPrice:
        """The average over the period; an estimate while any day's index is incomplete."""
        complete = {day: value for day, value in self.daily_index(assessments).items() if value is not None}
        return final_from_average(self.contract, complete, published_at=published_at, received_at=received_at,
                                  calendar=calendar)

    def missing_days(self, assessments: Mapping[date, Mapping[str, object]]) -> tuple[date, ...]:
        return tuple(day for day, value in self.daily_index(assessments).items() if value is None)
