"""Service performance KPI observations for capacity, storage, and transportation contracts (Section 23)."""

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
    ServiceMetricKind,
    _exact_decimal,
    _freeze_meta,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "ServicePerformanceObservation",
    "ServiceLevelEvaluation",
    "create_service_performance_observation",
    "evaluate_service_level",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ServicePerformanceObservation:
    """Immutable externally supplied operational service-performance KPI observation."""

    performance_id: str
    facility_id: str
    metric_kind: ServiceMetricKind | str
    observed_value: Decimal
    unit: str
    target_value: Decimal | None = None
    higher_is_better: bool = True
    facility_kind: FacilityKind | str = FacilityKind.PIPELINE
    contract_reference: str | None = None
    interval: ObservationWindow | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "performance_id", _text(self.performance_id, "performance_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "metric_kind",
            self.metric_kind if isinstance(self.metric_kind, ServiceMetricKind) else ServiceMetricKind(str(self.metric_kind)),
        )
        object.__setattr__(self, "observed_value", _exact_decimal(self.observed_value, "observed_value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.target_value is not None:
            object.__setattr__(self, "target_value", _exact_decimal(self.target_value, "target_value"))
        if not isinstance(self.higher_is_better, bool):
            raise TypeError("higher_is_better must be a bool")
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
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


@dataclass(frozen=True, slots=True, kw_only=True)
class ServiceLevelEvaluation:
    """Result of comparing an observed service KPI against its contractual target."""

    performance_id: str
    facility_id: str
    metric_kind: ServiceMetricKind
    observed_value: Decimal
    target_value: Decimal
    shortfall: Decimal
    is_compliant: bool
    unit: str


def create_service_performance_observation(
    performance_id: str,
    *,
    facility_id: str,
    metric_kind: ServiceMetricKind | str,
    observed_value: Decimal | int | str,
    unit: str,
    target_value: Decimal | int | str | None = None,
    **kwargs: Any,
) -> ServicePerformanceObservation:
    """Create an immutable :class:`ServicePerformanceObservation`."""
    return ServicePerformanceObservation(
        performance_id=performance_id,
        facility_id=facility_id,
        metric_kind=metric_kind,
        observed_value=observed_value,  # type: ignore[arg-type]
        unit=unit,
        target_value=target_value,  # type: ignore[arg-type]
        **kwargs,
    )


def evaluate_service_level(obs: ServicePerformanceObservation) -> ServiceLevelEvaluation:
    """Evaluate compliance and shortfall against ``obs.target_value`` respecting ``higher_is_better``."""
    if not isinstance(obs, ServicePerformanceObservation):
        raise TypeError("obs must be a ServicePerformanceObservation")
    if obs.target_value is None:
        raise ValueError("target_value is required to evaluate service-level compliance")
    if obs.higher_is_better:
        shortfall = max(_ZERO, obs.target_value - obs.observed_value)
        compliant = obs.observed_value >= obs.target_value
    else:
        shortfall = max(_ZERO, obs.observed_value - obs.target_value)
        compliant = obs.observed_value <= obs.target_value
    return ServiceLevelEvaluation(
        performance_id=obs.performance_id,
        facility_id=obs.facility_id,
        metric_kind=obs.metric_kind,
        observed_value=obs.observed_value,
        target_value=obs.target_value,
        shortfall=shortfall,
        is_compliant=compliant,
        unit=obs.unit,
    )
