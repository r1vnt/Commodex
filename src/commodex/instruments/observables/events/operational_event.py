"""Non-numerical operational event observations for capacity, storage, and supply contracts (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import OperationalEventKind, _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "OperationalEventObservation",
    "record_operational_event",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationalEventObservation:
    """Immutable externally supplied discrete operational event (service interrupted, trip, nomination cut, etc.)."""

    event_id: str
    facility_reference: str
    event_kind: OperationalEventKind | str
    occurred_at: datetime
    operator_reference: str | None = None
    notice_reference: str | None = None
    contract_reference: str | None = None
    description: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        object.__setattr__(self, "facility_reference", _text(self.facility_reference, "facility_reference"))
        object.__setattr__(
            self,
            "event_kind",
            self.event_kind if isinstance(self.event_kind, OperationalEventKind) else OperationalEventKind(str(self.event_kind).strip().lower()),
        )
        object.__setattr__(self, "occurred_at", _req_utc(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "operator_reference", _opt_text(self.operator_reference, "operator_reference"))
        object.__setattr__(self, "notice_reference", _opt_text(self.notice_reference, "notice_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "description", _opt_text(self.description, "description"))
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


def record_operational_event(
    event_id: str,
    *,
    facility_reference: str,
    event_kind: OperationalEventKind | str,
    occurred_at: datetime,
    **kwargs: Any,
) -> OperationalEventObservation:
    """Create an immutable :class:`OperationalEventObservation`."""
    return OperationalEventObservation(
        event_id=event_id,
        facility_reference=facility_reference,
        event_kind=event_kind,
        occurred_at=occurred_at,
        **kwargs,
    )
