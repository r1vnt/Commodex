"""Facility and terminal operating status observations (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import FacilityKind, OperatingState, _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "OperatingStatusObservation",
    "create_operating_status_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OperatingStatusObservation:
    """Immutable externally supplied point-in-time or interval facility operating status."""

    status_id: str
    facility_id: str
    operating_state: OperatingState | str
    observed_at: datetime
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    unit_id: str | None = None
    previous_state: OperatingState | str | None = None
    reason_code: str | None = None
    interval: ObservationWindow | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "status_id", _text(self.status_id, "status_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "operating_state",
            self.operating_state
            if isinstance(self.operating_state, OperatingState)
            else OperatingState(str(self.operating_state)),
        )
        object.__setattr__(self, "observed_at", _req_utc(self.observed_at, "observed_at"))
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        if self.previous_state is not None:
            object.__setattr__(
                self,
                "previous_state",
                self.previous_state
                if isinstance(self.previous_state, OperatingState)
                else OperatingState(str(self.previous_state)),
            )
        object.__setattr__(self, "reason_code", _opt_text(self.reason_code, "reason_code"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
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

    @property
    def is_operating(self) -> bool:
        """True if the facility is online, derated, or curtailed (producing/flowing), False otherwise."""
        return self.operating_state in (
            OperatingState.ONLINE,
            OperatingState.DERATED,
            OperatingState.CURTAILED,
        )


def create_operating_status_observation(
    status_id: str,
    *,
    facility_id: str,
    operating_state: OperatingState | str,
    observed_at: datetime,
    **kwargs: Any,
) -> OperatingStatusObservation:
    """Create an immutable :class:`OperatingStatusObservation`."""
    return OperatingStatusObservation(
        status_id=status_id,
        facility_id=facility_id,
        operating_state=operating_state,
        observed_at=observed_at,
        **kwargs,
    )
