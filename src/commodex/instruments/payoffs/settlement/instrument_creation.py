"""Instrument creation settlement outcome (e.g. swaption exercising into a commodity swap or forward) (Section 32.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import _freeze_mapping
from .types import BaseSettlementOutcome, PositionDirection, SettlementOutcomeKind

__all__ = ("InstrumentCreationOutcome",)


@dataclass(frozen=True, kw_only=True)
class InstrumentCreationOutcome(BaseSettlementOutcome):
    """Contractual creation of a new bilateral instrument (swap, forward, supply agreement) upon exercise."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.INSTRUMENT_CREATION
    instrument_template_reference: str
    instrument_kind: str  # e.g. "swap", "forward", "option"
    direction: PositionDirection
    quantity: Decimal
    unit: str | None = None
    agreed_terms: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.INSTRUMENT_CREATION)
        object.__setattr__(
            self, "instrument_template_reference", _text(self.instrument_template_reference, "instrument_template_reference")
        )
        object.__setattr__(self, "instrument_kind", _text(self.instrument_kind, "instrument_kind"))
        d = (
            self.direction
            if isinstance(self.direction, PositionDirection)
            else PositionDirection(str(self.direction))
        )
        object.__setattr__(self, "direction", d)
        q = _exact_decimal(self.quantity, "quantity")
        if q <= Decimal("0"):
            raise ValueError(f"InstrumentCreationOutcome.quantity must be > 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.unit is not None:
            object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "agreed_terms", _freeze_mapping(self.agreed_terms, "agreed_terms"))
        super().__post_init__()
