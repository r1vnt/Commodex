"""Independent location roles. LocationReference also accepts custom location types.

Shared with other instrument families through :mod:`commodex.instruments.base.delivery`.
"""

from ...base.delivery import (
    AdditionalLocationType,
    DeliveryLocations,
    DeliveryPointType,
    LocationReference,
)

__all__ = ["AdditionalLocationType", "DeliveryLocations", "DeliveryPointType", "LocationReference"]
