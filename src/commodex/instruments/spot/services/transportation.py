"""Short-term transport or terminal handling at the agreed service location."""

from dataclasses import dataclass

from ...cashflows.physical.transport_fees import TransportMode
from ..references import LocationReference
from .common import ServiceSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class TransportationSpot(ServiceSpot):
    mode: TransportMode
    destination: LocationReference | None = None

    def __post_init__(self):
        ServiceSpot.__post_init__(self)
        object.__setattr__(self, "mode", TransportMode.TRUCK if self.mode == "road" else TransportMode(self.mode))
        if self.destination is not None and not isinstance(self.destination, LocationReference):
            raise TypeError("Expected a transport destination")
