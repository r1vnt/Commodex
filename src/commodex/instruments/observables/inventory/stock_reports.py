"""External periodic stock-report constructors (Section 20)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from .types import InventoryObservation, StockReportRecord

__all__ = (
    "StockReportRecord",
    "create_stock_report",
)


def create_stock_report(
    report_id: str,
    *,
    reporting_agency: str,
    as_of_date: date,
    published_at: datetime,
    observations: Sequence[InventoryObservation],
    **kwargs: Any,
) -> StockReportRecord:
    """Create an immutable :class:`StockReportRecord` for a periodic external stock publication."""
    return StockReportRecord(
        report_id=report_id,
        reporting_agency=reporting_agency,
        as_of_date=as_of_date,
        published_at=published_at,
        observations=tuple(observations),
        **kwargs,
    )
