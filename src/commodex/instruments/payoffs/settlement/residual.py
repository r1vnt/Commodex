"""Residual settlement outcome capturing undischarged contractual performance (Section 32)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .types import BaseSettlementOutcome, SettlementOutcomeKind

__all__ = ("ResidualSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class ResidualSettlementOutcome(BaseSettlementOutcome):
    """Tracks remaining undischarged obligation after partial exercise, partial delivery, or partial payment."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.RESIDUAL
    original_outcome_id: str
    residual_outcome: BaseSettlementOutcome
    discharged_fraction: Decimal
    reason: str = "partial_discharge"

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.RESIDUAL)
        object.__setattr__(self, "original_outcome_id", _text(self.original_outcome_id, "original_outcome_id"))
        if not isinstance(self.residual_outcome, BaseSettlementOutcome):
            raise TypeError("residual_outcome must be a BaseSettlementOutcome")
        frac = _exact_decimal(self.discharged_fraction, "discharged_fraction")
        if frac < Decimal("0") or frac > Decimal("1"):
            raise ValueError(f"discharged_fraction must lie in [0, 1] (got {frac})")
        object.__setattr__(self, "discharged_fraction", frac)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        super().__post_init__()
