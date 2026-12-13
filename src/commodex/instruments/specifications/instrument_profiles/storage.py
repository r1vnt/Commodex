"""Physical and energy storage contract structure profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

STORAGE_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.STORAGE",
    instrument_family="storage",
    default_instrument_type=InstrumentType.CUSTOM,
    allowed_instrument_types=frozenset({InstrumentType.FORWARD, InstrumentType.OPTION, InstrumentType.STRUCTURED, InstrumentType.CUSTOM}),
    description="Commodity storage service contract (working capacity, injection and withdrawal rights).",
    attributes=(
        ("storage_capacity", "Working storage capacity volume or energy limit", "contractual", ("capacity", "storage_rights")),
        ("injection_capacity", "Maximum injection rate and constraints", "contractual", ("injection_rights",)),
        ("withdrawal_capacity", "Maximum withdrawal rate and constraints", "contractual", ("withdrawal_rights",)),
    ),
    required_sections=frozenset({"contractual", "lifecycle", "settlement"}),
)

__all__ = ["STORAGE_PROFILE"]
