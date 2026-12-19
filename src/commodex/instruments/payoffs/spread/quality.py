"""Commodity grade / quality spread payoff ``P_gradeA - P_gradeB`` (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("QualitySpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class QualitySpreadPayoff(BaseSpreadPayoff):
    """Grade/quality differential (e.g. sweet vs sour crude, high-grade vs standard ore)."""

    primary_grade_key: str
    secondary_grade_key: str
    primary_normalisation: LegNormalisationSpec | None = None
    secondary_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "primary_grade_key", _text(self.primary_grade_key, "primary_grade_key"))
        object.__setattr__(self, "secondary_grade_key", _text(self.secondary_grade_key, "secondary_grade_key"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="primary_grade",
                price_key=self.primary_grade_key,
                coefficient=Decimal("1"),
                normalisation=self.primary_normalisation,
                role="grade_a",
            ),
            SpreadLegSpec(
                leg_id="secondary_grade",
                price_key=self.secondary_grade_key,
                coefficient=Decimal("-1"),
                normalisation=self.secondary_normalisation,
                role="grade_b",
            ),
        )
