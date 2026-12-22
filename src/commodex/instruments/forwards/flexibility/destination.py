"""Choice among permitted cargo destinations, with restrictions and limited changes.

Destination restrictions reuse the cargo :class:`DestinationRestriction`, so
a destination that is prohibited by the contract can never be elected even
if it is listed as an option.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from ..delivery.cargo import CargoTerms, DestinationRestriction
from ..exceptions import ForwardValidationError
from .rights import ChoiceElection, ChoiceOutcome, ChoiceRight, resolve_choice

__all__ = ["DestinationFlexibility", "destination_flexibility_from_cargo", "resolve_destination"]


@dataclass(frozen=True, slots=True)
class DestinationFlexibility:
    right: ChoiceRight
    restriction: DestinationRestriction = field(default_factory=DestinationRestriction)

    def __post_init__(self):
        blocked = [o for o in self.right.options if self.restriction.violation(o)]
        if blocked:
            raise ForwardValidationError(f"Options include restricted destinations: {blocked}")


def destination_flexibility_from_cargo(terms: CargoTerms, *, holder: str, max_changes: int | None = 0,
                                       default: str | None = None) -> DestinationFlexibility:
    """The destination right a cargo's terms give ``holder`` (deadline from its notice period)."""
    right = next((r for r in terms.destination_rights if r.holder == holder), None)
    if right is None:
        raise ForwardValidationError(f"{holder} holds no destination right on {terms.cargo_id}")
    deadline = right.deadline or terms.effective_window.start - right.notice
    options = tuple(sorted(right.options | ({default} if default else set())))
    choice = ChoiceRight(f"{terms.cargo_id}-DEST-{holder}", holder, options, deadline, default=default,
                         amendable=bool(max_changes), max_changes=max_changes)
    return DestinationFlexibility(choice, terms.destinations)


def resolve_destination(flex: DestinationFlexibility, elections: Iterable[ChoiceElection], *,
                        as_of: datetime) -> ChoiceOutcome:
    return resolve_choice(flex.right, elections, as_of=as_of, check=lambda e: flex.restriction.violation(e.choice))
