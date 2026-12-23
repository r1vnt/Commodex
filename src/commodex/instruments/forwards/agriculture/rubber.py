"""Natural rubber forwards: delivery by grade and agreed physical form.

Latex is traded on dry rubber content: the payable quantity is the latex
quantity times the measured DRC.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..commodity import fraction, is_mass
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import AgriculturalForward

__all__ = ["RubberForm", "RubberForward"]


class RubberForm(StrEnum):
    BALE = "bale"
    SHEET = "sheet"
    CREPE = "crepe"
    LATEX = "latex"


@dataclass(frozen=True, slots=True, kw_only=True)
class RubberForward(AgriculturalForward):
    grade: str
    form: RubberForm
    packing: str | None = None
    minimum_drc: Decimal | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "grade", _text(self.grade, "grade"))
        object.__setattr__(self, "form", RubberForm(self.form))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        if self.packing is not None:
            object.__setattr__(self, "packing", _text(self.packing, "packing"))
        if self.minimum_drc is not None:
            if self.form is not RubberForm.LATEX:
                raise ForwardValidationError("Dry rubber content applies to latex")
            object.__setattr__(self, "minimum_drc", fraction(self.minimum_drc, "minimum DRC"))

    def delivery_problems(self, *, grade: str, form: str, packing: str | None = None) -> tuple[str, ...]:
        problems = []
        if grade != self.grade:
            problems.append(f"grade {grade} differs from the contracted {self.grade}")
        if RubberForm(form) is not self.form:
            problems.append(f"form {form} differs from the agreed {self.form.value}")
        if self.packing is not None and packing != self.packing:
            problems.append("packing differs from the agreed packing")
        return tuple(problems)

    def dry_rubber(self, latex: QuantityAmount, drc) -> QuantityAmount:
        if self.form is not RubberForm.LATEX:
            raise ForwardValidationError("Only latex is settled on dry rubber content")
        content = fraction(drc, "DRC")
        if self.minimum_drc is not None and content < self.minimum_drc:
            raise ForwardValidationError(f"DRC {content} is below the agreed minimum")
        return latex.scaled(content)
