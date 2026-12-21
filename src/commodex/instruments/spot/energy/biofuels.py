"""Feedstock and sustainability claims reference externally supplied evidence."""

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from .common import EnergySpot, references


class BiofuelType(StrEnum):
    ETHANOL = "ethanol"
    BIODIESEL = "biodiesel"
    RENEWABLE_DIESEL = "renewable_diesel"


@dataclass(frozen=True, slots=True, kw_only=True)
class BiofuelSpot(EnergySpot):
    fuel: BiofuelType
    feedstock: str
    sustainability_references: tuple[str, ...] = ()

    def __post_init__(self):
        EnergySpot.__post_init__(self)
        object.__setattr__(self, "fuel", BiofuelType(self.fuel))
        object.__setattr__(self, "feedstock", _text(self.feedstock, "feedstock"))
        object.__setattr__(self, "sustainability_references",
                           references(self.sustainability_references, "sustainability"))
