"""Inspection and assay of forward deliveries, through the shared lifecycle records."""

from __future__ import annotations

from ...lifecycle.delivery import AssayRecord, InspectionRecord
from ...lifecycle.delivery import record_assay as _record_assay
from ...lifecycle.delivery import record_inspection as _record_inspection
from ..exceptions import ForwardValidationError
from .physical import ForwardDelivery

__all__ = ["AssayRecord", "InspectionRecord", "record_assay", "record_inspection"]


def _check_delivery_id(delivery: ForwardDelivery, delivery_id) -> None:
    if delivery_id is not None and all(str(r.delivery_id) != str(delivery_id) for r in delivery.state.records):
        raise ForwardValidationError(f"No delivery {delivery_id} to inspect")


def record_inspection(delivery: ForwardDelivery, inspection: InspectionRecord, *, source_id: str) -> ForwardDelivery:
    """Keep the inspection result on the delivery; the latest inspection decides ``inspection_passed``."""
    _check_delivery_id(delivery, inspection.delivery_id)
    event = _record_inspection(delivery.state, inspection, source_id=source_id)
    return delivery.with_inspection(inspection, event)


def record_assay(delivery: ForwardDelivery, assay: AssayRecord, *, source_id: str) -> ForwardDelivery:
    _check_delivery_id(delivery, assay.delivery_id)
    return delivery.with_event(_record_assay(delivery.state, assay, source_id=source_id))
