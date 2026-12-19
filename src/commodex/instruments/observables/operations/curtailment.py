"""Operational curtailment observations for renewable and generation contracts (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    CurtailmentReason,
    FacilityKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "CurtailmentObservation",
    "create_curtailment_observation",
    "compute_curtailed_quantity",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class CurtailmentObservation:
    """Immutable externally supplied operational curtailment record (renewable PPA / grid constraint)."""

    curtailment_id: str
    facility_id: str
    curtailed_quantity: Decimal
    unit: str
    interval: ObservationWindow
    reason: CurtailmentReason | str = CurtailmentReason.GRID_CONGESTION
    facility_kind: FacilityKind | str = FacilityKind.RENEWABLE_GENERATOR
    potential_quantity: Decimal | None = None
    actual_quantity: Decimal | None = None
    is_compensated: bool | None = None
    instruction_reference: str | None = None
    system_operator_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "curtailment_id", _text(self.curtailment_id, "curtailment_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "curtailed_quantity", _non_negative_decimal(self.curtailed_quantity, "curtailed_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow")
        object.__setattr__(
            self,
            "reason",
            self.reason if isinstance(self.reason, CurtailmentReason) else CurtailmentReason(str(self.reason)),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        pot = _non_negative_decimal(self.potential_quantity, "potential_quantity") if self.potential_quantity is not None else None
        act = _non_negative_decimal(self.actual_quantity, "actual_quantity") if self.actual_quantity is not None else None
        if pot is not None and act is not None and act > pot:
            raise ValueError(f"actual_quantity ({act}) cannot exceed potential_quantity ({pot})")
        object.__setattr__(self, "potential_quantity", pot)
        object.__setattr__(self, "actual_quantity", act)
        if self.is_compensated is not None and not isinstance(self.is_compensated, bool):
            raise TypeError("is_compensated must be a bool or None")
        object.__setattr__(self, "instruction_reference", _opt_text(self.instruction_reference, "instruction_reference"))
        object.__setattr__(self, "system_operator_reference", _opt_text(self.system_operator_reference, "system_operator_reference"))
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


def create_curtailment_observation(
    curtailment_id: str,
    *,
    facility_id: str,
    interval: ObservationWindow,
    unit: str,
    curtailed_quantity: Decimal | int | str | None = None,
    potential_quantity: Decimal | int | str | None = None,
    actual_quantity: Decimal | int | str | None = None,
    **kwargs: Any,
) -> CurtailmentObservation:
    """Create a :class:`CurtailmentObservation` from explicit curtailed quantity or ``potential - actual``."""
    if curtailed_quantity is None:
        if potential_quantity is None or actual_quantity is None:
            raise ValueError("Provide curtailed_quantity or both potential_quantity and actual_quantity")
        curt = compute_curtailed_quantity(potential_quantity, actual_quantity)
    else:
        curt = _non_negative_decimal(curtailed_quantity, "curtailed_quantity")
    return CurtailmentObservation(
        curtailment_id=curtailment_id,
        facility_id=facility_id,
        curtailed_quantity=curt,
        unit=unit,
        interval=interval,
        potential_quantity=potential_quantity,  # type: ignore[arg-type]
        actual_quantity=actual_quantity,  # type: ignore[arg-type]
        **kwargs,
    )


def compute_curtailed_quantity(
    potential_quantity: Decimal | int | str,
    actual_quantity: Decimal | int | str,
) -> Decimal:
    """Compute curtailed quantity ``potential_quantity - actual_quantity`` (must be non-negative)."""
    pot = _non_negative_decimal(potential_quantity, "potential_quantity")
    act = _non_negative_decimal(actual_quantity, "actual_quantity")
    if act > pot:
        raise ValueError(f"actual_quantity ({act}) cannot exceed potential_quantity ({pot})")
    return pot - act
