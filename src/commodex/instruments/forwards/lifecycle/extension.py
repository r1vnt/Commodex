"""Extension of an existing forward's maturity or delivery period.

The same commitment continues under the same instrument identity, with a new
terms version. An automatic extension must name the contract clause that
provides for it; an agreed one is a supplied decision of the parties.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .definitions import ForwardEventType, forward_event

__all__ = ["ExtensionBasis", "ForwardExtension", "extend"]


class ExtensionBasis(StrEnum):
    AGREED = "agreed"
    AUTOMATIC = "automatic"


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardExtension:
    extension_id: str
    basis: ExtensionBasis
    effective_date: date
    recorded_at: datetime
    new_version: int | str
    new_maturity_date: date | None = None
    new_delivery_end: date | None = None
    clause_reference: str | None = None
    trigger: str | None = None
    reason: str = ""

    def __post_init__(self):
        object.__setattr__(self, "extension_id", _text(self.extension_id, "extension_id"))
        object.__setattr__(self, "basis", ExtensionBasis(self.basis))
        if self.new_maturity_date is None and self.new_delivery_end is None:
            raise ForwardValidationError("An extension moves the maturity date or the delivery period end")
        if self.basis is ExtensionBasis.AUTOMATIC and not (self.clause_reference and self.trigger):
            raise ForwardValidationError("An automatic extension names its contract clause and trigger")
        if not isinstance(self.recorded_at, datetime) or self.recorded_at.tzinfo is None:
            raise ForwardValidationError("recorded_at must be a timezone-aware datetime")


def extend(instrument, extension: ForwardExtension):
    """Return ``(extended_terms, events)``; the instrument identity is unchanged."""
    if not isinstance(extension, ForwardExtension):
        raise ForwardValidationError("Supply a forward extension")
    changes, events = {"version": extension.new_version}, []
    key = str(instrument.instrument_id)
    common = {"instrument_id": key, "effective_at": extension.effective_date, "recorded_at": extension.recorded_at}
    detail = {"extension_id": extension.extension_id, "basis": extension.basis.value,
              **({"clause": extension.clause_reference, "trigger": extension.trigger}
                 if extension.basis is ExtensionBasis.AUTOMATIC else {})}
    if extension.new_maturity_date is not None:
        old = instrument.maturity_date
        if old is None or extension.new_maturity_date <= old:
            raise ForwardValidationError("An extension must move the maturity date later")
        changes["maturity_date"] = extension.new_maturity_date
        events.append(forward_event(ForwardEventType.MATURITY_EXTENSION,
                                    event_id=f"{key}:extension:{extension.extension_id}:maturity",
                                    payload={**detail, "from": old.isoformat(),
                                             "to": extension.new_maturity_date.isoformat()}, **common))
    if extension.new_delivery_end is not None:
        terms = instrument.delivery_terms
        old = terms.delivery_end
        if old is None or extension.new_delivery_end <= old:
            raise ForwardValidationError("An extension must move the delivery period end later")
        changes["delivery_terms"] = replace(terms, delivery_end=extension.new_delivery_end)
        events.append(forward_event(ForwardEventType.DELIVERY_PERIOD_EXTENSION,
                                    event_id=f"{key}:extension:{extension.extension_id}:delivery",
                                    payload={**detail, "from": old.isoformat(),
                                             "to": extension.new_delivery_end.isoformat()}, **common))
    if str(extension.new_version) == str(instrument.version):
        raise ForwardValidationError("The extended terms need a new version")
    return replace(instrument, **changes), tuple(events)
