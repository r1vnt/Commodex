"""Commercial quotation basis context (flat price, benchmark differential, delivery terms)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import QuotationBasisType

__all__ = ["QuotationBasis"]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class QuotationBasis:
    """Commercial and physical basis context for interpreting a market quote."""

    basis_type: QuotationBasisType | str = QuotationBasisType.FLAT_PRICE
    commodity_id: str | None = None
    delivery_location: str | None = None
    benchmark_id: str | None = None
    incoterm: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "basis_type", QuotationBasisType(self.basis_type))
        object.__setattr__(self, "commodity_id", _opt_text(self.commodity_id, "commodity_id"))
        object.__setattr__(
            self, "delivery_location", _opt_text(self.delivery_location, "delivery_location")
        )
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "incoterm", _opt_text(self.incoterm, "incoterm"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
