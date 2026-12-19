"""Independent surveyor and inspection provenance records (Section 18.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .enums import InspectionStage
from .types import InspectionRecord

__all__ = (
    "InspectionRecord",
    "create_inspection_record",
)


def create_inspection_record(
    inspection_id: str,
    *,
    inspector_reference: str,
    inspection_stage: InspectionStage | str,
    location: str,
    inspected_at: datetime,
    **kwargs: Any,
) -> InspectionRecord:
    """Create an immutable :class:`InspectionRecord`."""
    return InspectionRecord(
        inspection_id=inspection_id,
        inspector_reference=inspector_reference,
        inspection_stage=inspection_stage,
        location=location,
        inspected_at=inspected_at,
        **kwargs,
    )
