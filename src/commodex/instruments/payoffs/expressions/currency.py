"""Explicit currency conversion expression node requiring an FX reference or explicit FX rate (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..primitives.dimensional import validate_unit_string
from .base import ExpressionNode, coerce_expression

__all__ = ("CurrencyConversion",)


@dataclass(frozen=True, slots=True)
class CurrencyConversion(ExpressionNode):
    """Explicit currency conversion ``convert_ccy(operand -> target_currency, fx=...)``.

    Requires either ``fx_reference`` (resolved from observations/fx_rates) or an
    explicit ``fx_rate`` expression (expressed as target_currency per source_currency,
    e.g. ``USD/EUR`` or dimensionless scalar applied to the source currency unit).
    """

    node_type: ClassVar[str] = "currency_conversion"
    operand: ExpressionNode
    target_currency: str
    fx_reference: str | None = None
    fx_rate: ExpressionNode | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))
        ccy = _text(self.target_currency, "target_currency").upper()
        if len(ccy) != 3 or not ccy.isalpha():
            raise ValueError(f"target_currency must be a 3-letter ISO currency code (got {ccy!r})")
        validate_unit_string(ccy)
        object.__setattr__(self, "target_currency", ccy)

        ref = _text(self.fx_reference, "fx_reference") if self.fx_reference is not None else None
        rate = coerce_expression(self.fx_rate) if self.fx_rate is not None else None
        if ref is None and rate is None:
            raise ValueError("CurrencyConversion requires either fx_reference or fx_rate")
        object.__setattr__(self, "fx_reference", ref)
        object.__setattr__(self, "fx_rate", rate)

    def children(self) -> tuple[ExpressionNode, ...]:
        if self.fx_rate is not None:
            return (self.operand, self.fx_rate)
        return (self.operand,)

    def to_symbolic(self) -> str:
        fx_part = self.fx_rate.to_symbolic() if self.fx_rate is not None else f"fx({self.fx_reference})"
        return f"convert_ccy({self.operand.to_symbolic()} -> {self.target_currency}, rate={fx_part})"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "type": self.node_type,
            "operand": self.operand.to_dict(),
            "target_currency": self.target_currency,
        }
        if self.fx_reference is not None:
            out["fx_reference"] = self.fx_reference
        if self.fx_rate is not None:
            out["fx_rate"] = self.fx_rate.to_dict()
        return out
