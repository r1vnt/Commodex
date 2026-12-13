"""Economic interpretation of a quotation, independent of its display unit."""

from dataclasses import dataclass

from ..identifiers import _text
from .enums import DifferentialRelationship, QuotationBasis


@dataclass(frozen=True, slots=True)
class QuotationBasisSpecification:
    basis: QuotationBasis = QuotationBasis.OUTRIGHT
    reference: str | None = None
    relationship: DifferentialRelationship | None = None
    formula_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "basis", QuotationBasis(self.basis))
        for name in ("reference", "formula_id"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.relationship is not None:
            object.__setattr__(self, "relationship", DifferentialRelationship(self.relationship))
        if self.basis == QuotationBasis.DIFFERENTIAL:
            if self.relationship is None or self.reference is None:
                raise ValueError("A differential requires a reference and an explicit relationship")
        elif self.relationship is not None:
            raise ValueError("Differential relationship requires a differential basis")
        if self.relationship == DifferentialRelationship.CONTRACTUAL and not self.formula_id:
            raise ValueError("Contractual differential requires a formula_id")
