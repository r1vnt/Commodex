"""Procurement and sales tender allocations."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..contracts import TenderAward, TenderType
from ..enums import TradeDirection
from ..exceptions import SpotValidationError
from .awards import AwardBatch


@dataclass(frozen=True, slots=True, kw_only=True)
class TenderAwards(AwardBatch):
    tender_id: str
    tender_type: TenderType

    def __post_init__(self):
        object.__setattr__(self, "tender_id", _text(self.tender_id, "tender"))
        object.__setattr__(self, "tender_type", TenderType(self.tender_type))
        self._validate_batch(self.direction)
        for allocation in self.allocations:
            award = allocation.contract.award
            if (not isinstance(award, TenderAward) or award.tender_id != self.tender_id
                    or award.tender_type != self.tender_type):
                raise SpotValidationError("Expected an award from the specified tender and side")

    @property
    def direction(self):
        return TradeDirection.BUY if self.tender_type == TenderType.PROCUREMENT else TradeDirection.SELL

    def to_trades(self):
        return self._trades(self.direction)
