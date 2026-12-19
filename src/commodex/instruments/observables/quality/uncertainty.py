"""Laboratory measurement uncertainty helpers (Section 18.3)."""

from __future__ import annotations

from decimal import Decimal

from .detection_limits import require_quantified_value
from .types import LaboratoryUncertainty, QualityObservation

__all__ = (
    "LaboratoryUncertainty",
    "create_laboratory_uncertainty",
    "uncertainty_interval",
    "measurements_consistent_within_uncertainty",
)


def create_laboratory_uncertainty(
    standard_uncertainty: Decimal | int | str,
    *,
    unit: str,
    coverage_factor: Decimal | int | str = Decimal("2"),
    relative_uncertainty: Decimal | int | str | None = None,
    repeatability: Decimal | int | str | None = None,
    reproducibility: Decimal | int | str | None = None,
    notes: str = "",
) -> LaboratoryUncertainty:
    """Create an immutable :class:`LaboratoryUncertainty`."""
    return LaboratoryUncertainty(
        standard_uncertainty=standard_uncertainty,  # type: ignore[arg-type]
        unit=unit,
        coverage_factor=coverage_factor,  # type: ignore[arg-type]
        relative_uncertainty=relative_uncertainty,  # type: ignore[arg-type]
        repeatability=repeatability,  # type: ignore[arg-type]
        reproducibility=reproducibility,  # type: ignore[arg-type]
        notes=notes,
    )


def uncertainty_interval(obs: QualityObservation) -> tuple[Decimal, Decimal]:
    """Return ``(value - U, value + U)`` using expanded uncertainty ``k * u``."""
    val = require_quantified_value(obs)
    if obs.uncertainty is None:
        raise ValueError(f"Quality observation {obs.attribute_reference!r} has no uncertainty metadata")
    if obs.uncertainty.unit.lower() != obs.measurement_unit.lower():
        raise ValueError(
            f"Uncertainty unit ({obs.uncertainty.unit}) != measurement_unit ({obs.measurement_unit})"
        )
    u = obs.uncertainty.expanded_uncertainty
    return (val - u, val + u)


def measurements_consistent_within_uncertainty(
    first: QualityObservation,
    second: QualityObservation,
) -> bool:
    """Return ``True`` if ``|v1 - v2| <= U1 + U2`` (combined expanded uncertainty overlap test)."""
    v1 = require_quantified_value(first)
    v2 = require_quantified_value(second)
    if first.uncertainty is None or second.uncertainty is None:
        raise ValueError("Both observations must carry LaboratoryUncertainty metadata")
    if first.measurement_unit.lower() != second.measurement_unit.lower():
        raise ValueError(
            f"Measurement unit mismatch ({first.measurement_unit} vs {second.measurement_unit})"
        )
    return abs(v1 - v2) <= (first.uncertainty.expanded_uncertainty + second.uncertainty.expanded_uncertainty)
