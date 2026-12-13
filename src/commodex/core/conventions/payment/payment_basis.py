"""Monetary payment basis conventions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from .enums import PaymentBasisType

__all__ = ["PaymentBasisRule"]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite() or result <= 0 or result > Decimal(1):
        raise ValueError(f"{name} must be in (0, 1]")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class PaymentBasisRule:
    """Defines what share and currency of a contractual obligation is payable."""

    basis_type: PaymentBasisType | str = PaymentBasisType.FULL_INVOICE
    currency: str = "USD"
    payable_fraction: Decimal = Decimal(1)
    rounding_mode: RoundingMode | str = RoundingMode.HALF_UP
    decimal_places: int | None = 2
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "basis_type", PaymentBasisType(self.basis_type))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(
            self, "payable_fraction", _decimal(self.payable_fraction, "payable_fraction")
        )
        object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
