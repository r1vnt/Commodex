"""Below-detection-limit (< LOD) and above-quantification-limit (> ULOQ) handling (Section 18.3).

A result below the detection limit must NOT automatically be represented as an exact zero.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .enums import DetectionLimitKind, DetectionStatus
from .types import DetectionLimit, QualityObservation

__all__ = (
    "DetectionLimit",
    "create_below_detection_limit_observation",
    "create_above_quantification_limit_observation",
    "is_censored_observation",
    "require_quantified_value",
)


def create_below_detection_limit_observation(
    attribute_reference: str,
    *,
    detection_limit: Decimal | int | str,
    measurement_unit: str,
    limit_kind: DetectionLimitKind | str = DetectionLimitKind.METHOD_DETECTION_LIMIT,
    method_reference: str | None = None,
    **kwargs: Any,
) -> QualityObservation:
    """Create a left-censored ``< LOD`` :class:`QualityObservation` with ``measured_value=None`` (never exact zero)."""
    kwargs.pop("measured_value", None)
    kwargs.pop("detection_status", None)
    kwargs.pop("detection_limit", None)
    dl = DetectionLimit(
        limit_value=detection_limit,  # type: ignore[arg-type]
        unit=measurement_unit,
        limit_kind=limit_kind,
        method_reference=method_reference,
    )
    return QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=None,
        measurement_unit=measurement_unit,
        detection_limit=dl,
        detection_status=DetectionStatus.BELOW_DETECTION_LIMIT,
        measurement_method_reference=kwargs.pop("measurement_method_reference", method_reference),
        **kwargs,
    )


def create_above_quantification_limit_observation(
    attribute_reference: str,
    *,
    upper_limit: Decimal | int | str,
    measurement_unit: str,
    method_reference: str | None = None,
    **kwargs: Any,
) -> QualityObservation:
    """Create a right-censored ``> ULOQ`` :class:`QualityObservation` with ``measured_value=None``."""
    kwargs.pop("measured_value", None)
    kwargs.pop("detection_status", None)
    kwargs.pop("detection_limit", None)
    dl = DetectionLimit(
        limit_value=upper_limit,  # type: ignore[arg-type]
        unit=measurement_unit,
        limit_kind=DetectionLimitKind.UPPER_QUANTIFICATION_LIMIT,
        method_reference=method_reference,
    )
    return QualityObservation(
        attribute_reference=attribute_reference,
        measured_value=None,
        measurement_unit=measurement_unit,
        detection_limit=dl,
        detection_status=DetectionStatus.ABOVE_QUANTIFICATION_LIMIT,
        measurement_method_reference=kwargs.pop("measurement_method_reference", method_reference),
        **kwargs,
    )


def is_censored_observation(obs: QualityObservation) -> bool:
    if not isinstance(obs, QualityObservation):
        raise TypeError("obs must be a QualityObservation")
    return obs.is_censored


def require_quantified_value(obs: QualityObservation) -> Decimal:
    """Return the exact quantified ``Decimal`` value, raising ``ValueError`` for censored (< LOD / > ULOQ) observations."""
    if not isinstance(obs, QualityObservation):
        raise TypeError("obs must be a QualityObservation")
    if obs.is_censored or obs.measured_value is None:
        lim = f" (limit={obs.detection_limit.limit_value} {obs.detection_limit.unit})" if obs.detection_limit else ""
        raise ValueError(
            f"Quality observation {obs.attribute_reference!r} is censored ({obs.detection_status.value!r}){lim}; "
            "refusing to substitute an exact numeric value (such as zero)"
        )
    return obs.measured_value
