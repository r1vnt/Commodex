"""Future pipeline, rail, road or terminal services.

A transportation commitment reserves throughput between an entry point and
an exit point (or handling at a terminal) from a future commencement date.
Network codes, nominations, balancing and tariffs in full belong to a
dedicated Transportation instrument family.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...cashflows.physical.transport_fees import TransportMode
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .common import ServiceCommitment

__all__ = ["TransportMode", "TransportationCommitment"]


@dataclass(frozen=True, slots=True, kw_only=True)
class TransportationCommitment(ServiceCommitment):
    dedicated_family = "transportation"

    mode: TransportMode
    entry_point: str
    exit_point: str | None = None

    def __post_init__(self):
        ServiceCommitment.__post_init__(self)
        mode = TransportMode.TRUCK if self.mode == "road" else TransportMode(self.mode)
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "entry_point", _text(self.entry_point, "entry point"))
        if mode is TransportMode.TERMINAL:
            if self.exit_point is not None:
                raise ForwardValidationError("Terminal services have a single location")
        else:
            if self.exit_point is None:
                raise ForwardValidationError("Transportation needs an exit point")
            object.__setattr__(self, "exit_point", _text(self.exit_point, "exit point"))
            if self.exit_point == self.entry_point:
                raise ForwardValidationError("Entry and exit points must differ")
