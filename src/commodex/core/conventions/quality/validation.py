"""Validation for physical commodity quality conventions and measured attributes."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from .types import QualityConvention

__all__ = [
    "QualityValidationError",
    "validate_quality_convention",
    "validate_quality_measurements",
]


class QualityValidationError(ValueError):
    """Structured validation error for quality conventions and measurements."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"{category}: {message}")


def validate_quality_convention(convention: QualityConvention) -> None:
    """Validate internal consistency of specifications, rejection limits, and splitting limits."""
    if not isinstance(convention, QualityConvention):
        raise QualityValidationError("structural", "Expected a QualityConvention")

    spec_ids = {s.attribute_id for s in convention.specifications}
    for spec in convention.specifications:
        if spec.rejection_rule is not None:
            if (
                spec.minimum_value is not None
                and spec.rejection_rule.minimum_limit is not None
                and spec.rejection_rule.minimum_limit > spec.minimum_value
            ):
                raise QualityValidationError(
                    "threshold",
                    f"Specification {spec.attribute_id!r} rejection minimum_limit cannot exceed minimum_value",
                )
            if (
                spec.maximum_value is not None
                and spec.rejection_rule.maximum_limit is not None
                and spec.rejection_rule.maximum_limit < spec.maximum_value
            ):
                raise QualityValidationError(
                    "threshold",
                    f"Specification {spec.attribute_id!r} rejection maximum_limit cannot be below maximum_value",
                )

    for split in convention.splitting_limits:
        if split.attribute_id not in spec_ids:
            raise QualityValidationError(
                "referential",
                f"SplittingLimitRule references unknown attribute_id {split.attribute_id!r}",
            )


def validate_quality_measurements(
    convention: QualityConvention,
    measurements: Mapping[str, Decimal | int],
) -> None:
    """Validate ``measurements`` against ``convention``, raising :class:`QualityValidationError` on failure."""
    if not isinstance(convention, QualityConvention):
        raise QualityValidationError("structural", "Expected a QualityConvention")
    try:
        convention.validate_quality(measurements)
    except (TypeError, ValueError) as exc:
        raise QualityValidationError("quality", str(exc)) from exc
