"""Quality attribute tolerances and laboratory assay splitting limits."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "QualityToleranceRule",
    "SplittingLimitRule",
    "is_within_quality_tolerance",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _decimal(value: object, name: str, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    return result


@dataclass(frozen=True, slots=True)
class QualityToleranceRule:
    """Permitted deviation around a target quality attribute value."""

    attribute_id: str
    lower_tolerance: Decimal | None = None
    upper_tolerance: Decimal | None = None
    measurement_unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "attribute_id", _text(self.attribute_id, "attribute_id"))
        if self.lower_tolerance is not None:
            object.__setattr__(
                self, "lower_tolerance", _decimal(self.lower_tolerance, "lower_tolerance")
            )
        if self.upper_tolerance is not None:
            object.__setattr__(
                self, "upper_tolerance", _decimal(self.upper_tolerance, "upper_tolerance")
            )
        if self.lower_tolerance is None and self.upper_tolerance is None:
            raise ValueError("QualityToleranceRule requires lower_tolerance, upper_tolerance, or both")
        object.__setattr__(
            self, "measurement_unit", _opt_text(self.measurement_unit, "measurement_unit")
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class SplittingLimitRule:
    """Maximum difference between buyer and seller assays before invoking an umpire laboratory."""

    attribute_id: str
    splitting_limit: Decimal
    measurement_unit: str | None = None
    umpire_rule: str = "middle_of_three"
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "attribute_id", _text(self.attribute_id, "attribute_id"))
        object.__setattr__(
            self, "splitting_limit", _decimal(self.splitting_limit, "splitting_limit")
        )
        object.__setattr__(
            self, "measurement_unit", _opt_text(self.measurement_unit, "measurement_unit")
        )
        object.__setattr__(self, "umpire_rule", _text(self.umpire_rule, "umpire_rule"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def is_within_quality_tolerance(
    measured_value: Decimal | int,
    target_value: Decimal | int,
    rule: QualityToleranceRule,
) -> bool:
    """Return ``True`` if ``measured_value`` lies within ``rule`` around ``target_value``."""
    if not isinstance(rule, QualityToleranceRule):
        raise TypeError("rule must be a QualityToleranceRule")
    m = _decimal(measured_value, "measured_value", allow_negative=True)
    t = _decimal(target_value, "target_value", allow_negative=True)
    if rule.lower_tolerance is not None and m < t - rule.lower_tolerance:
        return False
    if rule.upper_tolerance is not None and m > t + rule.upper_tolerance:
        return False
    return True
