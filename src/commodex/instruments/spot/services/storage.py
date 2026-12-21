"""Short-term storage at a specified facility."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from .common import ServiceSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageSpot(ServiceSpot):
    """Optional reference to an allocated tank, bay or other storage space."""

    space_reference: str | None = None

    def __post_init__(self):
        ServiceSpot.__post_init__(self)
        if self.space_reference is not None:
            object.__setattr__(self, "space_reference", _text(self.space_reference, "space reference"))
