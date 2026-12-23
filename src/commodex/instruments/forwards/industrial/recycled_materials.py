"""Recycled material forwards: future recycled and recovered material supply.

Recovered material is bought by grade code with a contamination limit.
Within the limit, contamination is deducted from the payable weight; above
it the load can be rejected. Recycled-content claims are checked against the
certified recycled fraction and the agreed source (post-consumer,
post-industrial or pre-consumer).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ...spot.industrial.recycled_materials import RecycledMaterial
from ..commodity import fraction, is_mass
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward

__all__ = ["RecycledLoad", "RecycledMaterial", "RecycledMaterialForward", "RecycledSource"]


class RecycledSource(StrEnum):
    POST_CONSUMER = "post_consumer"
    POST_INDUSTRIAL = "post_industrial"
    PRE_CONSUMER = "pre_consumer"


@dataclass(frozen=True, slots=True)
class RecycledLoad:
    payable: QuantityAmount
    rejectable: bool
    problems: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class RecycledMaterialForward(IndustrialForward):
    product: RecycledMaterial
    grade_code: str
    source: RecycledSource
    maximum_contamination: Decimal
    deduct_contamination: bool = True
    minimum_recycled_content: Decimal | None = None

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "product", RecycledMaterial(self.product))
        object.__setattr__(self, "grade_code", _text(self.grade_code, "grade code"))
        object.__setattr__(self, "source", RecycledSource(self.source))
        object.__setattr__(self, "maximum_contamination", fraction(self.maximum_contamination, "maximum contamination"))
        if self.minimum_recycled_content is not None:
            object.__setattr__(self, "minimum_recycled_content",
                               fraction(self.minimum_recycled_content, "minimum recycled content"))
        self.require_quantity_unit(is_mass, "a mass")

    def assess_load(self, gross: QuantityAmount, *, contamination, source: RecycledSource | str | None = None,
                    recycled_content=None) -> RecycledLoad:
        level = fraction(contamination, "contamination")
        problems, rejectable = [], False
        if level > self.maximum_contamination:
            rejectable = True
            problems.append(f"contamination {level} is above the limit {self.maximum_contamination}")
        if source is not None and RecycledSource(source) is not self.source:
            problems.append(f"material is {RecycledSource(source).value}, not {self.source.value}")
        if self.minimum_recycled_content is not None:
            if recycled_content is None:
                problems.append("recycled content is not certified")
            elif fraction(recycled_content, "recycled content") < self.minimum_recycled_content:
                problems.append(f"recycled content {recycled_content} is below {self.minimum_recycled_content}")
        payable = gross.scaled(1 - level) if self.deduct_contamination else gross
        return RecycledLoad(payable, rejectable, tuple(problems))
