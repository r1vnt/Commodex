"""Selection among eligible delivery points.

Built from the core :class:`DeliveryOptionalityRule` where one exists. The
elected location carries its differential reference so pricing can apply it;
no differential is calculated here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ....core.conventions.contract import DeliveryOptionalityRule
from ..exceptions import ForwardValidationError
from .rights import ChoiceElection, ChoiceOutcome, ChoiceRight, resolve_choice

__all__ = ["LocationFlexibility", "LocationOutcome", "resolve_location"]


@dataclass(frozen=True, slots=True)
class LocationFlexibility:
    right: ChoiceRight
    primary: str
    differentials: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if self.primary not in self.right.options:
            raise ForwardValidationError("The primary location must be an eligible option")
        unknown = set(self.differentials) - set(self.right.options)
        if unknown:
            raise ForwardValidationError(f"Differentials given for ineligible locations: {sorted(unknown)}")
        object.__setattr__(self, "differentials", dict(self.differentials))

    @classmethod
    def from_rule(cls, rule: DeliveryOptionalityRule, *, right_id: str, holder: str, deadline: datetime,
                  amendable: bool = False, differentials: Mapping[str, str] | None = None) -> LocationFlexibility:
        """Eligible locations from the core rule; the primary location is the default."""
        options = (rule.primary_location, *rule.alternative_locations)
        right = ChoiceRight(right_id, holder, options, deadline, default=rule.primary_location, amendable=amendable)
        if differentials is None and rule.location_differential_reference:
            differentials = {loc: rule.location_differential_reference for loc in rule.alternative_locations}
        return cls(right, rule.primary_location, differentials or {})


@dataclass(frozen=True, slots=True)
class LocationOutcome:
    outcome: ChoiceOutcome
    location: str | None
    differential_reference: str | None


def resolve_location(flex: LocationFlexibility, elections: Iterable[ChoiceElection], *, as_of: datetime,
                     notice: timedelta | None = None, delivery_start: datetime | None = None) -> LocationOutcome:
    """The elected (or defaulted) delivery point; ``notice`` before ``delivery_start`` is enforced if given."""

    def check(election):
        if notice is not None and delivery_start is not None and election.made_at > delivery_start - notice:
            return "made inside the notice period"
        return None

    outcome = resolve_choice(flex.right, elections, as_of=as_of, check=check)
    location = outcome.choice
    return LocationOutcome(outcome, location, flex.differentials.get(location) if location else None)
