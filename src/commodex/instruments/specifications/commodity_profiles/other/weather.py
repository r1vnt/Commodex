"""Weather derivatives (HDD, CDD, wind, rainfall, solar) specification profile schema."""

from __future__ import annotations

from ...enums import CommoditySector, SettlementType
from ..base import CASH_SETTLEMENTS, CommodityProfile, make_profile

WEATHER_PROFILE: CommodityProfile = make_profile(
    profile_id="OTHER.WEATHER",
    commodity_family="weather",
    sector=CommoditySector.WEATHER,
    description="Schema for cash-settled weather index derivatives (HDD, CDD, precipitation, wind, irradiance).",
    common_attributes=(
        ("station", "Meteorological observation station identifier (e.g. WMO/ICAO code)", "underlying", ("station_id", "location_id")),
        ("observation_index", "Weather index definition (HDD, CDD, cumulative rainfall, wind speed)", "underlying", ("index_id", "weather_index")),
        ("period", "Accumulation or observation period definition", "pricing", ("pricing_period", "observation_period")),
        ("index_multiplier", "Monetary tick value per index point", "quantity", ("contract_multiplier", "tick_value")),
    ),
    supported_settlements=CASH_SETTLEMENTS,
    typical_quantity_units=("day",),
    typical_quotation_units=("USD/day",),
    optional_attributes=("reference_temperature", "backup_station", "data_cleaning_provider", "cap_payout"),
)

__all__ = ["WEATHER_PROFILE"]
