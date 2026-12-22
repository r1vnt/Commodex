"""Rollovers: five things that look alike and must stay distinct.

1. ``EXTENSION`` - the existing commitment continues with a later date.
2. ``TERMINATE_AND_REPLACE`` - the existing forward ends and a new one is executed.
3. ``ADDITIONAL_FORWARD`` - a new forward alongside an existing one, which is untouched.
4. ``AUTOMATIC_EXTENSION`` - an extension the contract itself provides for.
5. ``ANALYTICAL_SERIES`` - a rolling forward series built for analysis. This is
   not a contractual event: it belongs to the calendar rolling and market data
   infrastructure (``core.calendar.rolling``) and produces no lifecycle events here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .definitions import ForwardEventType, forward_event
from .extension import ExtensionBasis, ForwardExtension, extend

__all__ = ["Rollover", "RolloverKind", "roll"]


class RolloverKind(StrEnum):
    EXTENSION = "extension"
    TERMINATE_AND_REPLACE = "terminate_and_replace"
    ADDITIONAL_FORWARD = "additional_forward"
    AUTOMATIC_EXTENSION = "automatic_extension"
    ANALYTICAL_SERIES = "analytical_series"


@dataclass(frozen=True, slots=True, kw_only=True)
class Rollover:
    rollover_id: str
    kind: RolloverKind
    existing_instrument_id: str
    effective_date: date | None = None
    recorded_at: datetime | None = None
    extension: ForwardExtension | None = None
    termination_id: str | None = None
    replacement_instrument_id: str | None = None
    new_instrument_id: str | None = None
    series_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "rollover_id", _text(self.rollover_id, "rollover_id"))
        object.__setattr__(self, "kind", RolloverKind(self.kind))
        kind = self.kind
        if kind in (RolloverKind.EXTENSION, RolloverKind.AUTOMATIC_EXTENSION):
            wanted = ExtensionBasis.AGREED if kind is RolloverKind.EXTENSION else ExtensionBasis.AUTOMATIC
            if not isinstance(self.extension, ForwardExtension) or self.extension.basis is not wanted:
                raise ForwardValidationError(f"A {kind.value} needs a {wanted.value} extension")
        elif kind is RolloverKind.TERMINATE_AND_REPLACE:
            if not (self.termination_id and self.replacement_instrument_id):
                raise ForwardValidationError("Terminate-and-replace names the termination and the replacement")
            if self.replacement_instrument_id == self.existing_instrument_id:
                raise ForwardValidationError("The replacement is a different instrument")
        elif kind is RolloverKind.ADDITIONAL_FORWARD:
            if not self.new_instrument_id or self.new_instrument_id == self.existing_instrument_id:
                raise ForwardValidationError("An additional forward is a different instrument")
        elif not self.series_reference:
            raise ForwardValidationError("An analytical series names the rolling series it belongs to")
        if self.is_contractual:
            if type(self.effective_date) is not date:
                raise ForwardValidationError("A contractual rollover has an effective date")
            if not isinstance(self.recorded_at, datetime) or self.recorded_at.tzinfo is None:
                raise ForwardValidationError("recorded_at must be a timezone-aware datetime")
        if kind not in (RolloverKind.EXTENSION, RolloverKind.AUTOMATIC_EXTENSION) and self.extension is not None:
            raise ForwardValidationError(f"A {kind.value} is not an extension")

    @property
    def is_contractual(self) -> bool:
        return self.kind is not RolloverKind.ANALYTICAL_SERIES

    @property
    def existing_continues(self) -> bool:
        return self.kind is not RolloverKind.TERMINATE_AND_REPLACE


def roll(instrument, rollover: Rollover):
    """Return ``(terms_of_the_existing_forward, events)``.

    Only extensions change the existing forward's terms. Terminate-and-replace
    records the termination of the existing forward, linked to its
    replacement; the replacement has its own execution events. An additional
    forward and an analytical series leave the existing forward untouched.
    """
    if not isinstance(rollover, Rollover):
        raise ForwardValidationError("Supply a rollover")
    if str(instrument.instrument_id) != rollover.existing_instrument_id:
        raise ForwardValidationError("The rollover refers to another forward")
    if rollover.kind in (RolloverKind.EXTENSION, RolloverKind.AUTOMATIC_EXTENSION):
        return extend(instrument, rollover.extension)
    if rollover.kind is RolloverKind.TERMINATE_AND_REPLACE:
        key = rollover.existing_instrument_id
        event = forward_event(ForwardEventType.FULL_TERMINATION, event_id=f"{key}:termination:{rollover.termination_id}",
                              instrument_id=key, effective_at=rollover.effective_date,
                              recorded_at=rollover.recorded_at,
                              payload={"rollover_id": rollover.rollover_id, "reason": "rolled",
                                       "replacement_instrument_id": rollover.replacement_instrument_id})
        return instrument, (event,)
    return instrument, ()
