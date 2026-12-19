"""Barrier-crossed event observations for barrier options and structured products (Section 27.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    BarrierKind,
    BarrierMonitoringBasis,
    _exact_decimal,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "BarrierEventObservation",
    "evaluate_barrier_event",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BarrierEventObservation:
    """Immutable observation of whether a contractual barrier level was touched or crossed.

    Observing a barrier breach is distinct from knocking in/out an option in Lifecycle.
    """

    barrier_event_id: str
    underlying_reference: str
    barrier_kind: BarrierKind | str
    barrier_level: Decimal
    observed_level: Decimal
    unit: str
    is_breached: bool
    observed_at: datetime
    monitoring_basis: BarrierMonitoringBasis | str = BarrierMonitoringBasis.DAILY_SETTLEMENT
    inclusive_touch: bool = True
    contract_reference: str | None = None
    source_observation_reference: str | None = None
    source_reference: str | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.CALCULATED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "barrier_event_id", _text(self.barrier_event_id, "barrier_event_id"))
        object.__setattr__(self, "underlying_reference", _text(self.underlying_reference, "underlying_reference"))
        object.__setattr__(
            self,
            "barrier_kind",
            self.barrier_kind if isinstance(self.barrier_kind, BarrierKind) else BarrierKind(str(self.barrier_kind).strip().lower()),
        )
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        object.__setattr__(self, "observed_level", _exact_decimal(self.observed_level, "observed_level"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if not isinstance(self.is_breached, bool):
            raise TypeError("is_breached must be a bool")
        object.__setattr__(self, "observed_at", _req_utc(self.observed_at, "observed_at"))
        object.__setattr__(
            self,
            "monitoring_basis",
            self.monitoring_basis
            if isinstance(self.monitoring_basis, BarrierMonitoringBasis)
            else BarrierMonitoringBasis(str(self.monitoring_basis).strip().lower()),
        )
        if not isinstance(self.inclusive_touch, bool):
            raise TypeError("inclusive_touch must be a bool")
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "source_observation_reference", _opt_text(self.source_observation_reference, "source_observation_reference"))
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


def _is_barrier_breached(
    observed: Decimal,
    barrier: Decimal,
    kind: BarrierKind,
    *,
    inclusive_touch: bool,
) -> bool:
    if kind in (BarrierKind.UP_AND_IN, BarrierKind.UP_AND_OUT):
        return observed >= barrier if inclusive_touch else observed > barrier
    if kind in (BarrierKind.DOWN_AND_IN, BarrierKind.DOWN_AND_OUT):
        return observed <= barrier if inclusive_touch else observed < barrier
    raise ValueError(
        f"Cannot infer directional breach automatically for barrier_kind={kind.value!r}; "
        "construct BarrierEventObservation with explicit is_breached"
    )


def evaluate_barrier_event(
    barrier_event_id: str,
    *,
    underlying_reference: str,
    barrier_kind: BarrierKind | str,
    barrier_level: Decimal | int | str,
    observed_level: Decimal | int | str,
    unit: str,
    observed_at: datetime,
    inclusive_touch: bool = True,
    **kwargs: Any,
) -> BarrierEventObservation:
    """Evaluate a directional up/down barrier observation against an observed market level."""
    kind = barrier_kind if isinstance(barrier_kind, BarrierKind) else BarrierKind(str(barrier_kind).strip().lower())
    b_lvl = _exact_decimal(barrier_level, "barrier_level")
    o_lvl = _exact_decimal(observed_level, "observed_level")
    breached = _is_barrier_breached(o_lvl, b_lvl, kind, inclusive_touch=inclusive_touch)
    return BarrierEventObservation(
        barrier_event_id=barrier_event_id,
        underlying_reference=underlying_reference,
        barrier_kind=kind,
        barrier_level=b_lvl,
        observed_level=o_lvl,
        unit=unit,
        is_breached=breached,
        observed_at=observed_at,
        inclusive_touch=inclusive_touch,
        **kwargs,
    )
