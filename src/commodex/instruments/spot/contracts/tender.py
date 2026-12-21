"""Procurement and sales tender outcomes supplied externally."""

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from .auction import Award


class TenderType(StrEnum):
    PROCUREMENT = "procurement"
    SALES = "sales"


@dataclass(frozen=True, slots=True, kw_only=True)
class TenderAward(Award):
    tender_id: str
    tender_type: TenderType

    def __post_init__(self):
        Award.__post_init__(self)
        object.__setattr__(self, "tender_id", _text(self.tender_id, "tender"))
        object.__setattr__(self, "tender_type", TenderType(self.tender_type))
