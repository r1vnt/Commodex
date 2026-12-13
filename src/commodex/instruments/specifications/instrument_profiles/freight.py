"""Freight FFA and charter contract structure profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

FREIGHT_INSTRUMENT_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.FREIGHT",
    instrument_family="freight",
    default_instrument_type=InstrumentType.FORWARD,
    allowed_instrument_types=frozenset(
        {InstrumentType.SPOT, InstrumentType.FORWARD, InstrumentType.FUTURE, InstrumentType.SWAP, InstrumentType.OPTION, InstrumentType.CUSTOM}
    ),
    description="Maritime freight derivative or charter structure (route, vessel class, pricing basis).",
    attributes=(
        ("route", "Baltic/route code or load-discharge port pair", "underlying", ("route_id",)),
        ("vessel_class", "Standardised vessel or container class", "underlying", ("vessel_type",)),
        ("pricing_basis", "Voyage USD/tonne, Worldscale, or time-charter USD/day pricing basis", "quotation", ("charter_basis", "voyage_or_time_charter_basis")),
    ),
    required_sections=frozenset({"underlying", "quotation", "settlement"}),
)

__all__ = ["FREIGHT_INSTRUMENT_PROFILE"]
