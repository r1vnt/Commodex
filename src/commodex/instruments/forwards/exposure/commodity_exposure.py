"""Commodity and grade-specific commitments.

:func:`commodity_exposures` gives one record per contract leg keyed by
commodity and grade. :func:`commodity_summary` totals purchases and sales
per commodity, grade and unit. Different units are never combined: a
conversion between them is a contractual or analytical choice made
elsewhere.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction

from ...base.enums import TradeDirection
from ..quantities.fixed import QuantityAmount
from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
)

__all__ = ["CommodityPosition", "commodity_exposures", "commodity_summary"]


def commodity_exposures(items) -> tuple[ForwardExposure, ...]:
    result = []
    for leg_id, contract in contract_legs(items):
        quantity = contracted(contract)
        status = CalculationStatus.DETERMINED if quantity is not None else CalculationStatus.UNDETERMINED
        result.append(ForwardExposure(exposure_type=ForwardExposureType.COMMODITY, quantity=quantity,
                                      calculation_status=status, **base_fields(contract, leg_id)))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class CommodityPosition:
    commodity_id: str
    grade_id: str | None
    unit: str
    purchases: QuantityAmount
    sales: QuantityAmount
    undetermined: int

    @property
    def net(self) -> QuantityAmount:
        """Purchases minus sales: a reporting figure, not a netting right."""
        return self.purchases - self.sales


def commodity_summary(exposures: Iterable[ForwardExposure]) -> tuple[CommodityPosition, ...]:
    """Gross purchases and sales per (commodity, grade, unit); undetermined quantities are counted."""
    totals: dict[tuple, list] = {}
    undetermined: dict[tuple[str, str | None], int] = {}
    for item in exposures:
        grade = item.grade.grade_id if item.grade is not None else None
        commodity = item.commodity.commodity_id
        if item.quantity is None:
            undetermined[(commodity, grade)] = undetermined.get((commodity, grade), 0) + 1
            continue
        row = totals.setdefault((commodity, grade, item.quantity.unit), [Fraction(0), Fraction(0)])
        row[0 if item.direction is TradeDirection.BUY else 1] += item.quantity.exact
    result = [CommodityPosition(c, g, u, QuantityAmount.from_fraction(b, u), QuantityAmount.from_fraction(s, u),
                                undetermined.pop((c, g), 0))
              for (c, g, u), (b, s) in sorted(totals.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2]))]
    return tuple(result)
