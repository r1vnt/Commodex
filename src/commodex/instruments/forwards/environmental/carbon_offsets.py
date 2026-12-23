"""Carbon offset forwards: future delivery of eligible carbon offset credits.

On top of programme, vintage, project, methodology and verification
eligibility, an offset contract may restrict the credit category (removal
only, for example) and require a host-country corresponding adjustment.
Both are read from the batch's supplied attributes (``category`` and
``corresponding_adjustment``).
"""

from __future__ import annotations

from dataclasses import dataclass

from ...observables.environmental.types import CarbonCreditCategory
from ..exceptions import ForwardValidationError
from .common import CertificateBatch, EnvironmentalForward

__all__ = ["CarbonCreditCategory", "CarbonOffsetForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonOffsetForward(EnvironmentalForward):
    categories: tuple[CarbonCreditCategory, ...] = ()
    corresponding_adjustment_required: bool = False

    def __post_init__(self):
        EnvironmentalForward.__post_init__(self)
        if isinstance(self.categories, str):
            raise ForwardValidationError("Supply a collection of credit categories")
        object.__setattr__(self, "categories", tuple(CarbonCreditCategory(c) for c in self.categories))

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        found = []
        category = batch.attributes.get("category")
        if self.categories and category not in {c.value for c in self.categories}:
            found.append(f"credit category {category} is not eligible")
        if self.corresponding_adjustment_required and batch.attributes.get("corresponding_adjustment") != "yes":
            found.append("no corresponding adjustment is recorded")
        return found
