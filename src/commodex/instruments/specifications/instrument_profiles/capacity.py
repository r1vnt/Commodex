"""Infrastructure and transportation capacity contract structure profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

CAPACITY_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.CAPACITY",
    instrument_family="capacity",
    default_instrument_type=InstrumentType.CUSTOM,
    allowed_instrument_types=frozenset({InstrumentType.FORWARD, InstrumentType.SWAP, InstrumentType.CUSTOM}),
    description="Pipeline, transmission, terminal, or transport capacity contract (capacity unit, availability, period).",
    attributes=(
        ("capacity_unit", "Contracted capacity measurement unit (e.g. MW, MWh/day, MMBtu/day)", "contractual", ("quantity_unit", "unit")),
        ("availability", "Firmness, curtailment, or availability guarantee terms", "contractual", ("firmness", "capacity_rights")),
        ("period", "Contracted capacity service period and schedule", "lifecycle", ("delivery_period", "expiry")),
    ),
    required_sections=frozenset({"quantity", "lifecycle", "settlement"}),
)

__all__ = ["CAPACITY_PROFILE"]
