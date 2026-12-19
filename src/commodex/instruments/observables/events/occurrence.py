"""Binary event occurrence and contractual-condition satisfaction observations (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "EventOccurrenceObservation",
    "record_event_occurrence",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EventOccurrenceObservation:
    """Immutable externally supplied observation of whether a defined condition or event occurred."""

    occurrence_id: str
    condition_reference: str
    occurred: bool
    observed_at: datetime
    occurred_at: datetime | None = None
    contract_reference: str | None = None
    evidence_reference: str | None = None
    description: str | None = None
    source_reference: str | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "occurrence_id", _text(self.occurrence_id, "occurrence_id"))
        object.__setattr__(self, "condition_reference", _text(self.condition_reference, "condition_reference"))
        if not isinstance(self.occurred, bool):
            raise TypeError("occurred must be a bool")
        object.__setattr__(self, "observed_at", _req_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "occurred_at", _opt_utc(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference"))
        object.__setattr__(self, "description", _opt_text(self.description, "description"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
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


def record_event_occurrence(
    occurrence_id: str,
    *,
    condition_reference: str,
    occurred: bool,
    observed_at: datetime,
    **kwargs: Any,
) -> EventOccurrenceObservation:
    """Create an immutable :class:`EventOccurrenceObservation`."""
    return EventOccurrenceObservation(
        occurrence_id=occurrence_id,
        condition_reference=condition_reference,
        occurred=occurred,
        observed_at=observed_at,
        **kwargs,
    )
