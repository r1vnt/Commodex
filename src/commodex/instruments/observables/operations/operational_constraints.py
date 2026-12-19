"""Dynamic operational facility constraint observations (Section 23)."""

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
    FacilityKind,
    OperationalConstraintKind,
    _exact_decimal,
    _freeze_meta,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "OperationalConstraintObservation",
    "create_operational_constraint",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationalConstraintObservation:
    """Immutable externally supplied active operational constraint (min load, max output, pressure, etc.)."""

    constraint_id: str
    facility_id: str
    constraint_kind: OperationalConstraintKind | str
    unit: str
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    is_binding: bool = True
    unit_id: str | None = None
    reason: str | None = None
    effective_window: ObservationWindow | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "constraint_id", _text(self.constraint_id, "constraint_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "constraint_kind",
            self.constraint_kind
            if isinstance(self.constraint_kind, OperationalConstraintKind)
            else OperationalConstraintKind(str(self.constraint_kind)),
        )
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        lb = _exact_decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        ub = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if lb is None and ub is None:
            raise ValueError("At least one of lower_bound or upper_bound must be provided")
        if lb is not None and ub is not None and lb > ub:
            raise ValueError(f"lower_bound ({lb}) cannot exceed upper_bound ({ub})")
        object.__setattr__(self, "lower_bound", lb)
        object.__setattr__(self, "upper_bound", ub)
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        if not isinstance(self.is_binding, bool):
            raise TypeError("is_binding must be a bool")
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        if self.effective_window is not None and not isinstance(self.effective_window, ObservationWindow):
            raise TypeError("effective_window must be an ObservationWindow or None")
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

    def is_satisfied(self, value: Decimal | int | str) -> bool:
        """Return True if ``value`` (in ``self.unit``) lies within declared bounds."""
        dec = _exact_decimal(value, "value")
        if self.lower_bound is not None and dec < self.lower_bound:
            return False
        if self.upper_bound is not None and dec > self.upper_bound:
            return False
        return True


def create_operational_constraint(
    constraint_id: str,
    *,
    facility_id: str,
    constraint_kind: OperationalConstraintKind | str,
    unit: str,
    lower_bound: Decimal | int | str | None = None,
    upper_bound: Decimal | int | str | None = None,
    **kwargs: Any,
) -> OperationalConstraintObservation:
    """Create an immutable :class:`OperationalConstraintObservation`."""
    return OperationalConstraintObservation(
        constraint_id=constraint_id,
        facility_id=facility_id,
        constraint_kind=constraint_kind,
        unit=unit,
        lower_bound=lower_bound,  # type: ignore[arg-type]
        upper_bound=upper_bound,  # type: ignore[arg-type]
        **kwargs,
    )
