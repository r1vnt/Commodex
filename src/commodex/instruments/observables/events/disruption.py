"""Market, pricing, delivery, and settlement disruption event observations (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import DisruptionCategory, _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "DisruptionEventObservation",
    "record_disruption_event",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DisruptionEventObservation:
    """Immutable externally supplied disruption notice or market/delivery disruption observation."""

    disruption_id: str
    category: DisruptionCategory | str
    started_at: datetime
    ended_at: datetime | None = None
    affected_reference: str | None = None
    venue_or_source_reference: str | None = None
    notice_reference: str | None = None
    contractual_determination_reference: str | None = None
    description: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "disruption_id", _text(self.disruption_id, "disruption_id"))
        object.__setattr__(
            self,
            "category",
            self.category if isinstance(self.category, DisruptionCategory) else DisruptionCategory(str(self.category).strip().lower()),
        )
        start = _req_utc(self.started_at, "started_at")
        end = _opt_utc(self.ended_at, "ended_at")
        if end is not None and end < start:
            raise ValueError("ended_at cannot precede started_at")
        object.__setattr__(self, "started_at", start)
        object.__setattr__(self, "ended_at", end)
        object.__setattr__(self, "affected_reference", _opt_text(self.affected_reference, "affected_reference"))
        object.__setattr__(self, "venue_or_source_reference", _opt_text(self.venue_or_source_reference, "venue_or_source_reference"))
        object.__setattr__(self, "notice_reference", _opt_text(self.notice_reference, "notice_reference"))
        object.__setattr__(
            self,
            "contractual_determination_reference",
            _opt_text(self.contractual_determination_reference, "contractual_determination_reference"),
        )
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


def record_disruption_event(
    disruption_id: str,
    *,
    category: DisruptionCategory | str,
    started_at: datetime,
    **kwargs: Any,
) -> DisruptionEventObservation:
    """Create an immutable :class:`DisruptionEventObservation`."""
    return DisruptionEventObservation(
        disruption_id=disruption_id,
        category=category,
        started_at=started_at,
        **kwargs,
    )
