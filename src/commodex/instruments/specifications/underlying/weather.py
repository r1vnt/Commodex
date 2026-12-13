"""Weather observation identity. The lifecycle supplies its observation period."""

from dataclasses import dataclass

from ..identifiers import _text
from .enums import UnderlyingType


@dataclass(frozen=True, slots=True)
class WeatherUnderlying:
    observation_index: str
    station_id: str | None = None
    underlying_type = UnderlyingType.WEATHER_INDEX

    def __post_init__(self):
        object.__setattr__(self, "observation_index", _text(self.observation_index, "observation_index"))
        if self.station_id is not None:
            object.__setattr__(self, "station_id", _text(self.station_id, "station_id"))
