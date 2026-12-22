"""Externally supplied quantity measurements and inspection evidence."""

from datetime import datetime

from ..delivery import InspectionEvidence, InspectionRecord
from ..quantities import record_quantity


def measurement(data, source_id):
    fields = dict(data)
    fields.pop("instrument_id")
    for key in ("observed_at", "published_at"):
        if key in fields:
            fields[key] = datetime.fromisoformat(fields[key])
    return record_quantity(**fields, source=source_id)


def inspection(data):
    fields = dict(data)
    fields["inspected_at"] = datetime.fromisoformat(fields["inspected_at"])
    return InspectionEvidence(inspection=InspectionRecord(**fields))
