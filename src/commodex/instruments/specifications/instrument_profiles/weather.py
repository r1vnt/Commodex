"""Weather derivative contract structure profile."""

from __future__ import annotations

from ..commodity_profiles.base import CASH_SETTLEMENTS
from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

WEATHER_INSTRUMENT_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.WEATHER",
    instrument_family="weather",
    default_instrument_type=InstrumentType.SWAP,
    allowed_instrument_types=frozenset(
        {InstrumentType.FUTURE, InstrumentType.SWAP, InstrumentType.OPTION, InstrumentType.STRUCTURED, InstrumentType.CUSTOM}
    ),
    description="Cash-settled weather contract structure (observation index, multiplier, measurement period).",
    attributes=(
        ("observation_index", "Weather index (HDD, CDD, CAT, precipitation, wind, irradiance)", "underlying", ("index_id", "weather_index")),
        ("multiplier", "Monetary value per unit of weather index", "quantity", ("index_multiplier", "contract_multiplier", "tick_value")),
        ("measurement_period", "Weather accumulation / observation window", "lifecycle", ("observation_period", "period")),
    ),
    supported_settlements=CASH_SETTLEMENTS,
    required_sections=frozenset({"underlying", "quantity", "lifecycle", "settlement"}),
)

__all__ = ["WEATHER_INSTRUMENT_PROFILE"]
