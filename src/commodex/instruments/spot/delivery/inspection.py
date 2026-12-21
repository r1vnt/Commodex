"""Associate inspection evidence with a specific shipment without deciding acceptance."""

from dataclasses import dataclass

from ...lifecycle.delivery import AssayRecord, InspectionRecord, record_assay, record_inspection
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class InspectionEvidence:
    inspection: InspectionRecord
    assays: tuple[AssayRecord, ...] = ()
    sampling_records: tuple[str, ...] = ()
    quantity_certificate: str | None = None
    quality_certificate: str | None = None
    dispute_reference: str | None = None

    def __post_init__(self):
        inspection = self.inspection
        if not isinstance(inspection, InspectionRecord) or not inspection.delivery_id:
            raise SpotValidationError("Inspection must identify a delivery")
        assays = tuple(self.assays)
        for assay in assays:
            if not isinstance(assay, AssayRecord) or (
                assay.instrument_id, assay.delivery_id
            ) != (inspection.instrument_id, inspection.delivery_id):
                raise SpotValidationError("Assay does not apply to the inspected delivery")
        object.__setattr__(self, "assays", assays)
        if isinstance(self.sampling_records, str):
            raise TypeError("Expected sample references")
        object.__setattr__(self, "sampling_records", tuple(_text(s, "sample") for s in self.sampling_records))
        for name in ("quantity_certificate", "quality_certificate", "dispute_reference"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))


__all__ = ["InspectionEvidence", "AssayRecord", "InspectionRecord", "record_assay", "record_inspection"]
