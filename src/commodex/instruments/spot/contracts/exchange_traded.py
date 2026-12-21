"""Organised market and governing rules."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..identifiers import VenueId


@dataclass(frozen=True, slots=True, kw_only=True)
class ExchangeTerms:
    venue_id: VenueId
    rulebook_reference: str

    def __post_init__(self):
        object.__setattr__(self, "venue_id", VenueId(self.venue_id))
        object.__setattr__(self, "rulebook_reference", _text(self.rulebook_reference, "rulebook"))
