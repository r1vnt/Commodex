"""Prompt purchase of a voyage or other freight service."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..references import LocationReference
from .common import ServiceSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightSpot(ServiceSpot):
    """The service location identifies the origin."""

    destination: LocationReference
    voyage_reference: str | None = None

    def __post_init__(self):
        ServiceSpot.__post_init__(self)
        if not isinstance(self.destination, LocationReference):
            raise TypeError("Expected a freight destination")
        if self.voyage_reference is not None:
            object.__setattr__(self, "voyage_reference", _text(self.voyage_reference, "voyage reference"))
