"""Formal laboratory report record constructors (Section 18.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from .types import AssayRecord, LaboratoryResultRecord

__all__ = (
    "LaboratoryResultRecord",
    "create_laboratory_result",
)


def create_laboratory_result(
    report_id: str,
    *,
    laboratory_reference: str,
    assays: Sequence[AssayRecord],
    reported_at: datetime,
    **kwargs: Any,
) -> LaboratoryResultRecord:
    """Create an immutable :class:`LaboratoryResultRecord`."""
    return LaboratoryResultRecord(
        report_id=report_id,
        laboratory_reference=laboratory_reference,
        assays=tuple(assays),
        reported_at=reported_at,
        **kwargs,
    )
