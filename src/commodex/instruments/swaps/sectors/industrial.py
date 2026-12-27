"""Industrial swaps: plastics, chemicals and pulp (section 15.6).

These settle on assessments that are often published once a month. A swap
on a monthly assessment uses that one published price for the period; it
must not be set up to average daily fixings that do not exist. Weekly
assessments are averaged over the month.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from .common import SectorSwap, text

__all__ = ["AssessmentFrequency", "IndustrialSwap"]


class AssessmentFrequency(StrEnum):
    MONTHLY = "monthly"  # one published price a month
    WEEKLY = "weekly"  # several published prices, averaged


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialSwap(SectorSwap):
    """Plastics, chemicals or pulp on a monthly or weekly assessment."""

    sector: ClassVar[str] = "industrial"

    product: str
    publication: AssessmentFrequency

    def _check(self) -> None:
        text(self.product, "product")
        object.__setattr__(self, "publication", AssessmentFrequency(self.publication))
        self._require_floating("An industrial swap")
        if self.publication is AssessmentFrequency.MONTHLY:
            self._require_single_fixing("A swap on a monthly assessment")
        else:
            self._require_averaging("A swap on a weekly assessment")
        self._require_price_conversion("An industrial swap")
