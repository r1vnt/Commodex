"""Provisional pricing rules for contracts subject to later finalisation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from ..settlement.rounding import round_decimal

__all__ = [
    "ProvisionalPriceEvaluation",
    "ProvisionalPricingRule",
    "evaluate_provisional_price",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class ProvisionalPricingRule:
    """Contractual rule governing preliminary pricing prior to final confirmation."""

    provisional_basis: str
    finalisation_trigger: str
    provisional_factor: Decimal = Decimal(1)
    allow_retroactive_true_up: bool = True
    max_finalisation_days: int | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "provisional_basis", _text(self.provisional_basis, "provisional_basis")
        )
        object.__setattr__(
            self,
            "finalisation_trigger",
            _text(self.finalisation_trigger, "finalisation_trigger"),
        )
        object.__setattr__(
            self,
            "provisional_factor",
            _decimal(self.provisional_factor, "provisional_factor", allow_negative=False, allow_zero=False),
        )
        if type(self.allow_retroactive_true_up) is not bool:
            raise TypeError("allow_retroactive_true_up must be a bool")
        if self.max_finalisation_days is not None:
            if (
                isinstance(self.max_finalisation_days, bool)
                or not isinstance(self.max_finalisation_days, int)
                or self.max_finalisation_days < 0
            ):
                raise ValueError("max_finalisation_days must be a non-negative integer")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class ProvisionalPriceEvaluation:
    """Auditable provisional price subject to later finalisation."""

    provisional_price: Decimal
    unscaled_price: Decimal
    provisional_basis: str
    finalisation_trigger: str
    is_provisional: bool = True


def evaluate_provisional_price(
    rule: ProvisionalPricingRule,
    estimated_price: Decimal | int,
    *,
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
) -> ProvisionalPriceEvaluation:
    """Construct a preliminary contractual price from an estimated/provisional reference."""
    if not isinstance(rule, ProvisionalPricingRule):
        raise TypeError("rule must be a ProvisionalPricingRule")
    raw = _decimal(estimated_price, "estimated_price")
    scaled = raw * rule.provisional_factor
    if decimal_places is not None:
        scaled = round_decimal(
            scaled,
            mode=RoundingMode.HALF_UP if rounding_mode is None else rounding_mode,
            decimal_places=decimal_places,
        )
    return ProvisionalPriceEvaluation(
        provisional_price=scaled,
        unscaled_price=raw,
        provisional_basis=rule.provisional_basis,
        finalisation_trigger=rule.finalisation_trigger,
        is_provisional=True,
    )
