"""Documentary event observations for physical commodity contracts (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import DocumentaryEventKind, _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "DocumentaryEventObservation",
    "record_documentary_event",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DocumentaryEventObservation:
    """Immutable externally supplied documentary milestone (B/L received, assay cert, LC opened/drawn, etc.)."""

    event_id: str
    document_reference: str
    event_kind: DocumentaryEventKind | str
    occurred_at: datetime
    contract_reference: str | None = None
    shipment_reference: str | None = None
    issuer_or_bank_reference: str | None = None
    recipient_reference: str | None = None
    is_compliant_presentation: bool | None = None
    discrepancy_notes: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        object.__setattr__(self, "document_reference", _text(self.document_reference, "document_reference"))
        object.__setattr__(
            self,
            "event_kind",
            self.event_kind if isinstance(self.event_kind, DocumentaryEventKind) else DocumentaryEventKind(str(self.event_kind).strip().lower()),
        )
        object.__setattr__(self, "occurred_at", _req_utc(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "shipment_reference", _opt_text(self.shipment_reference, "shipment_reference"))
        object.__setattr__(self, "issuer_or_bank_reference", _opt_text(self.issuer_or_bank_reference, "issuer_or_bank_reference"))
        object.__setattr__(self, "recipient_reference", _opt_text(self.recipient_reference, "recipient_reference"))
        if self.is_compliant_presentation is not None and not isinstance(self.is_compliant_presentation, bool):
            raise TypeError("is_compliant_presentation must be a bool or None")
        object.__setattr__(self, "discrepancy_notes", _opt_text(self.discrepancy_notes, "discrepancy_notes"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def record_documentary_event(
    event_id: str,
    *,
    document_reference: str,
    event_kind: DocumentaryEventKind | str,
    occurred_at: datetime,
    **kwargs: Any,
) -> DocumentaryEventObservation:
    """Create an immutable :class:`DocumentaryEventObservation`."""
    return DocumentaryEventObservation(
        event_id=event_id,
        document_reference=document_reference,
        event_kind=event_kind,
        occurred_at=occurred_at,
        **kwargs,
    )
