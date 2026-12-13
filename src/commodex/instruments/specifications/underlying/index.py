"""Commodity and route-based freight indices."""

from dataclasses import dataclass

from ..identifiers import _text
from .enums import UnderlyingType


@dataclass(frozen=True, slots=True)
class IndexUnderlying:
    index_id: str
    route_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "index_id", _text(self.index_id, "index_id"))
        if self.route_id is not None:
            object.__setattr__(self, "route_id", _text(self.route_id, "route_id"))

    @property
    def underlying_type(self):
        return UnderlyingType.FREIGHT_INDEX if self.route_id else UnderlyingType.INDEX
