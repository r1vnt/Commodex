"""Typed sub-components for decomposing specialised commodity cashflows without bloating ``CashFlow``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ..specifications.identifiers import _text
from .enums import CashFlowComponentKind, CashFlowDirection
from .identifiers import CurrencyCode
from .money import Money, _exact_decimal

__all__ = ("CashFlowComponent",)


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowComponent:
    """Single typed economic component contributing to a :class:`CashFlow` (e.g. quality diff, freight, tax)."""

    component_id: str
    kind: CashFlowComponentKind
    amount: Decimal
    currency: CurrencyCode
    direction: CashFlowDirection
    description: str | None = None
    reference_id: str | None = None
    taxable: bool = True
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        k = self.kind if isinstance(self.kind, CashFlowComponentKind) else CashFlowComponentKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        amt = _exact_decimal(self.amount, "CashFlowComponent.amount")
        if amt < Decimal("0"):
            raise ValueError(f"CashFlowComponent.amount must be >= 0 (got {amt}); use direction for sign")
        object.__setattr__(self, "amount", amt)
        ccy = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        object.__setattr__(self, "currency", ccy)
        d = self.direction if isinstance(self.direction, CashFlowDirection) else CashFlowDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "description"))
        if self.reference_id is not None:
            object.__setattr__(self, "reference_id", _text(self.reference_id, "reference_id"))
        if not isinstance(self.taxable, bool):
            raise TypeError("taxable must be a bool")
        object.__setattr__(
            self,
            "attributes",
            MappingProxyType({str(k): v for k, v in sorted(self.attributes.items(), key=lambda kv: str(kv[0]))})
            if self.attributes
            else MappingProxyType({}),
        )

    @property
    def signed_amount(self) -> Decimal:
        return self.amount * self.direction.sign

    @property
    def money(self) -> Money:
        return Money(self.signed_amount, self.currency)
