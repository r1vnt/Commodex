"""Seasonal package: forwards grouped into named seasons (summer, winter or any agreed season)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ._spans import span
from .multi_leg import ForwardStructure, StructureKind, _require

__all__ = ["Season", "seasonal_package"]


@dataclass(frozen=True, slots=True)
class Season:
    """A season's first and last delivery day, as agreed for this package."""

    label: str
    first_day: date
    last_day: date

    def __post_init__(self):
        object.__setattr__(self, "label", _text(self.label, "label"))
        if self.last_day < self.first_day:
            raise ForwardValidationError("A season ends after it starts")

    @property
    def bounds(self):
        return (datetime.combine(self.first_day, time(), UTC),
                datetime.combine(self.last_day + timedelta(days=1), time(), UTC))


def seasonal_package(structure_id: str, legs_by_season, *, seasons, **options) -> ForwardStructure:
    """``legs_by_season`` maps a season label to its legs; each leg must deliver inside its season."""
    seasons = {s.label: s for s in seasons}
    _require(len(seasons) >= 2, "A seasonal package has at least two seasons")
    legs = []
    for label, members in legs_by_season.items():
        _require(label in seasons, f"Unknown season {label}")
        low, high = seasons[label].bounds
        for leg in members:
            start, end = span(leg)
            _require(low <= start and end <= high, f"Leg {leg.leg_id} delivers outside {label}")
            legs.append(replace(leg, role=label))
    _require(len({leg.commodity_id for leg in legs}) == 1, "A seasonal package is in one commodity")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.SEASONAL_PACKAGE, legs=tuple(legs),
                            attributes={"seasons": tuple(seasons)}, **options)
