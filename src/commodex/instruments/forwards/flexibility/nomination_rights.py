"""Exercising contractual nomination rights.

A nomination right is the delivery nomination requirement plus when the
right opens and how many nominations it allows. Its status says whether it
is still outstanding; the nominations themselves are validated by
:func:`..delivery.nominations.resolve_delivery_nomination`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from ...specifications.identifiers import _text
from ..delivery.nominations import (
    DeliveryNomination,
    NominationRequirement,
    NominationView,
    resolve_delivery_nomination,
)
from ..delivery.windows import DeliveryWindow
from ..exceptions import ForwardValidationError
from ..quantities.tolerances import ToleranceBand
from .rights import RightStatus, aware

__all__ = ["NominationRight", "NominationRightState", "nomination_right_state"]


@dataclass(frozen=True, slots=True)
class NominationRight:
    right_id: str
    requirement: NominationRequirement
    window: DeliveryWindow
    opens_at: datetime | None = None
    max_nominations: int | None = None

    def __post_init__(self):
        object.__setattr__(self, "right_id", _text(self.right_id, "right_id"))
        if self.opens_at is not None:
            aware(self.opens_at, "opens_at")
        if self.max_nominations is not None and self.max_nominations < 1:
            raise ForwardValidationError("max_nominations must be at least one")

    @property
    def deadline(self) -> datetime:
        return self.requirement.deadline_for(self.window)


@dataclass(frozen=True, slots=True)
class NominationRightState:
    right: NominationRight
    status: RightStatus
    view: NominationView
    used: int
    remaining: int | None


def nomination_right_state(right: NominationRight, nominations: Iterable[DeliveryNomination], *, as_of: datetime,
                           band: ToleranceBand | None = None, locations: Iterable[str] = ()) -> NominationRightState:
    as_of = aware(as_of, "as_of")
    nominations = [n for n in nominations if right.opens_at is None or n.submitted_at >= right.opens_at]
    if right.max_nominations is not None:
        nominations = sorted(nominations, key=lambda n: n.submitted_at)[:right.max_nominations]
    view = resolve_delivery_nomination(right.requirement, nominations, window=right.window, as_of=as_of, band=band,
                                       locations=locations)
    used = sum(1 for _, reason in view.history if not reason)
    remaining = None if right.max_nominations is None else max(right.max_nominations - used, 0)
    closes = right.requirement.revisions_close(right.window)
    if right.opens_at is not None and as_of < right.opens_at:
        status = RightStatus.NOT_YET_OPEN
    elif view.nomination is None:
        status = RightStatus.OPEN if as_of <= right.deadline else RightStatus.LAPSED
    elif as_of <= closes and right.requirement.allow_revisions and remaining != 0:
        status = RightStatus.PARTIALLY_EXERCISED
    else:
        status = RightStatus.EXERCISED
    return NominationRightState(right, status, view, used, remaining)
