"""Industrial futures: lumber, plastics, fertiliser and other materials.

These differ mostly in configuration: a stated unit and stated grades, with
optional quality limits checked against supplied measurements.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from .common import (
    Measurement,
    QualityLimit,
    QualityResult,
    SectorContract,
    check_quality,
    text,
)

__all__ = ["IndustrialFuture", "IndustrialMaterial"]


class IndustrialMaterial(StrEnum):
    LUMBER = "lumber"
    PLASTICS = "plastics"
    FERTILISER = "fertiliser"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialFuture(SectorContract):
    """An industrial material with a stated unit and stated grades.

    ``stated_unit`` must be the contract's size unit, so a contract cannot
    silently be read in another unit. A deliverable contract lists its
    deliverable grades.
    """

    sector: ClassVar[str] = "industrial"

    material: IndustrialMaterial
    stated_unit: str
    quality_limits: tuple[QualityLimit, ...] = ()
    description: str = ""

    def _check(self) -> None:
        object.__setattr__(self, "material", IndustrialMaterial(self.material))
        object.__setattr__(self, "stated_unit", text(self.stated_unit, "stated_unit"))
        if self.stated_unit != self.contract.economics.size_unit:
            self._fail(f"the stated unit {self.stated_unit} is not the contract's size unit "
                       f"{self.contract.economics.size_unit}")
        if self.material is IndustrialMaterial.OTHER and not self.description.strip():
            self._fail("an 'other' material is described")
        if self.deliverable:
            self._require_deliverable("Industrial delivery")
            if not self.grade_ids:
                self._fail("a deliverable industrial contract lists its grades")
        object.__setattr__(self, "quality_limits", tuple(self.quality_limits))

    def check_quality(self, measurements: Iterable[Measurement]) -> QualityResult:
        return check_quality(self.quality_limits, measurements)
