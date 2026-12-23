"""Forestry forwards: future timber and lumber supply.

Sawn lumber is tallied by piece size; :meth:`TimberForward.tally_volume`
turns a tally into cubic metres from the nominal dimensions. Species, grade,
moisture after drying and chain-of-custody certification are checked per
delivery.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.industrial.forestry import ForestryProduct
from ..commodity import fraction, is_mass, is_volume, references
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward

__all__ = ["ForestryProduct", "PieceSize", "TimberForward"]


@dataclass(frozen=True, slots=True)
class PieceSize:
    """Nominal thickness and width in millimetres and length in metres."""

    thickness_mm: Decimal
    width_mm: Decimal
    length_m: Decimal

    def __post_init__(self):
        for name in ("thickness_mm", "width_mm", "length_m"):
            value = _exact_decimal(getattr(self, name), name)
            if value <= 0:
                raise ForwardValidationError(f"{name} must be positive")
            object.__setattr__(self, name, value)

    @property
    def volume_m3(self) -> Fraction:
        return Fraction(self.thickness_mm) * Fraction(self.width_mm) * Fraction(self.length_m) / 1_000_000


@dataclass(frozen=True, slots=True, kw_only=True)
class TimberForward(IndustrialForward):
    product: ForestryProduct
    species: tuple[str, ...]
    grade: str
    maximum_moisture: Decimal | None = None
    chain_of_custody: tuple[str, ...] = ()

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "product", ForestryProduct(self.product))
        species = references(self.species, "species")
        if not species:
            raise ForwardValidationError("List the eligible species")
        object.__setattr__(self, "species", species)
        object.__setattr__(self, "grade", _text(self.grade, "grade"))
        if self.maximum_moisture is not None:
            object.__setattr__(self, "maximum_moisture", fraction(self.maximum_moisture, "maximum moisture"))
        object.__setattr__(self, "chain_of_custody", references(self.chain_of_custody, "chain of custody"))
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a volume or mass")

    def tally_volume(self, tally: Mapping[PieceSize, int]) -> QuantityAmount:
        """Total nominal volume of a piece tally, in cubic metres."""
        total = Fraction(0)
        for size, count in tally.items():
            if not isinstance(size, PieceSize) or type(count) is not int or count < 0:
                raise ForwardValidationError("A tally maps piece sizes to whole piece counts")
            total += size.volume_m3 * count
        return QuantityAmount.from_fraction(total, "m^3")

    def delivery_problems(self, *, species: str, grade: str, moisture=None,
                          certificates: Iterable[str] = ()) -> tuple[str, ...]:
        found = []
        if species not in self.species:
            found.append(f"species {species} is not eligible")
        if grade != self.grade:
            found.append(f"grade {grade} is not {self.grade}")
        if self.maximum_moisture is not None:
            if moisture is None:
                found.append("moisture not measured")
            elif fraction(moisture, "moisture") > self.maximum_moisture:
                found.append(f"moisture {moisture} is above {self.maximum_moisture}")
        if missing := [c for c in self.chain_of_custody if c not in set(certificates)]:
            found.append(f"missing chain-of-custody certification {missing}")
        return tuple(found)
