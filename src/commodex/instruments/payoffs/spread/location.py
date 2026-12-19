"""Location / geographic hub spread payoff ``P_locA - P_locB`` (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec

__all__ = ("LocationSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class LocationSpreadPayoff(BaseSpreadPayoff):
    """Geographic location/hub price differential ``P_destination - P_origin - C``."""

    primary_location_key: str
    secondary_location_key: str
    primary_normalisation: LegNormalisationSpec | None = None
    secondary_normalisation: LegNormalisationSpec | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "primary_location_key", _text(self.primary_location_key, "primary_location_key"))
        object.__setattr__(self, "secondary_location_key", _text(self.secondary_location_key, "secondary_location_key"))
        super().__post_init__()

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        return (
            SpreadLegSpec(
                leg_id="primary_location",
                price_key=self.primary_location_key,
                coefficient=Decimal("1"),
                normalisation=self.primary_normalisation,
                role="location_a",
            ),
            SpreadLegSpec(
                leg_id="secondary_location",
                price_key=self.secondary_location_key,
                coefficient=Decimal("-1"),
                normalisation=self.secondary_normalisation,
                role="location_b",
            ),
        )
