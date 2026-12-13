"""Eligibility and approved clearing arrangements."""

from dataclasses import dataclass

from .._common import _members
from ..identifiers import _text
from .enums import ClearingEligibility


def _house_id(value):
    return _text(value, "clearing_house_id")


@dataclass(frozen=True, slots=True)
class ClearingSpecification:
    eligibility: ClearingEligibility
    clearing_house_ids: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "eligibility", ClearingEligibility(self.eligibility))
        houses = _members(self.clearing_house_ids, _house_id)
        if self.eligibility == ClearingEligibility.INELIGIBLE and houses:
            raise ValueError("Ineligible instrument cannot name approved clearing houses")
        object.__setattr__(self, "clearing_house_ids", houses)
