"""Provisional settlement outcome subject to later true-up or finalisation (Section 32.1)."""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from .types import BaseSettlementOutcome, SettlementOutcomeKind

__all__ = ("ProvisionalSettlementOutcome",)


@dataclass(frozen=True, kw_only=True)
class ProvisionalSettlementOutcome(BaseSettlementOutcome):
    """Wraps a provisional settlement outcome awaiting final assay, metering, or benchmark revision."""

    outcome_kind: SettlementOutcomeKind = SettlementOutcomeKind.PROVISIONAL
    provisional_outcome: BaseSettlementOutcome
    finalisation_trigger: str
    revision_number: int = 1
    prior_outcome_id: str | None = None
    true_up_required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome_kind", SettlementOutcomeKind.PROVISIONAL)
        if not isinstance(self.provisional_outcome, BaseSettlementOutcome):
            raise TypeError("provisional_outcome must be a BaseSettlementOutcome")
        object.__setattr__(self, "finalisation_trigger", _text(self.finalisation_trigger, "finalisation_trigger"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 1:
            raise ValueError("revision_number must be an int >= 1")
        if self.prior_outcome_id is not None:
            object.__setattr__(self, "prior_outcome_id", _text(self.prior_outcome_id, "prior_outcome_id"))
        super().__post_init__()
