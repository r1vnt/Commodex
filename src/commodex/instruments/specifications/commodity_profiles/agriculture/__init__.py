"""Agriculture commodity specification profiles."""

from .dairy import DAIRY_PROFILE
from .fertilisers import FERTILISERS_PROFILE
from .grains import GRAINS_PROFILE
from .livestock import LIVESTOCK_PROFILE
from .oilseeds import OILSEEDS_PROFILE
from .pulses import PULSES_PROFILE
from .softs import SOFTS_PROFILE
from .wool import WOOL_PROFILE

AGRICULTURE_PROFILES = (
    GRAINS_PROFILE,
    OILSEEDS_PROFILE,
    PULSES_PROFILE,
    SOFTS_PROFILE,
    LIVESTOCK_PROFILE,
    DAIRY_PROFILE,
    FERTILISERS_PROFILE,
    WOOL_PROFILE,
)

__all__ = [
    "AGRICULTURE_PROFILES",
    "DAIRY_PROFILE",
    "FERTILISERS_PROFILE",
    "GRAINS_PROFILE",
    "LIVESTOCK_PROFILE",
    "OILSEEDS_PROFILE",
    "PULSES_PROFILE",
    "SOFTS_PROFILE",
    "WOOL_PROFILE",
]
