"""Externally supplied terminal operational event observations (Section 22)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import LogisticsEventKind, _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "TerminalEventObservation",
    "create_terminal_event",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalEventObservation:
    """Immutable externally supplied terminal event record (jetty, berth, loading arm, tank ticket)."""

    terminal_event_id: str
    shipment_id: str
    terminal_id: str
    event_timestamp: datetime
    event_label: str
    event_kind: LogisticsEventKind | str = LogisticsEventKind.TERMINAL_EVENT
    port_id: str | None = None
    berth_or_bay: str | None = None
    tank_or_meter_reference: str | None = None
    ticket_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "terminal_event_id", _text(self.terminal_event_id, "terminal_event_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "terminal_id", _text(self.terminal_id, "terminal_id"))
        object.__setattr__(self, "event_timestamp", _req_utc(self.event_timestamp, "event_timestamp"))
        object.__setattr__(self, "event_label", _text(self.event_label, "event_label"))
        object.__setattr__(
            self,
            "event_kind",
            self.event_kind if isinstance(self.event_kind, LogisticsEventKind) else LogisticsEventKind(str(self.event_kind)),
        )
        object.__setattr__(self, "port_id", _opt_text(self.port_id, "port_id"))
        object.__setattr__(self, "berth_or_bay", _opt_text(self.berth_or_bay, "berth_or_bay"))
        object.__setattr__(self, "tank_or_meter_reference", _opt_text(self.tank_or_meter_reference, "tank_or_meter_reference"))
        object.__setattr__(self, "ticket_reference", _opt_text(self.ticket_reference, "ticket_reference"))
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
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def create_terminal_event(
    terminal_event_id: str,
    *,
    shipment_id: str,
    terminal_id: str,
    event_timestamp: datetime,
    event_label: str,
    **kwargs: Any,
) -> TerminalEventObservation:
    """Create an immutable :class:`TerminalEventObservation`."""
    return TerminalEventObservation(
        terminal_event_id=terminal_event_id,
        shipment_id=shipment_id,
        terminal_id=terminal_id,
        event_timestamp=event_timestamp,
        event_label=event_label,
        **kwargs,
    )
