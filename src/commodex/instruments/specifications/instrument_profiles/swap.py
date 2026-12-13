"""Commodity swap instrument structure profile."""

from __future__ import annotations

from ..commodity_profiles.base import CASH_SETTLEMENTS
from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

SWAP_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.SWAP",
    instrument_family="swap",
    default_instrument_type=InstrumentType.SWAP,
    description="Commodity swap structure (reference legs, pricing periods, payment frequency).",
    attributes=(
        ("reference_legs", "Fixed/floating or float/float swap leg references", "pricing", ("legs", "floating", "benchmark_id")),
        ("pricing_periods", "Observation and averaging pricing period rules", "pricing", ("pricing_period", "fixing_period", "observation_schedule")),
        ("payment_frequency", "Periodic cash-flow settlement frequency", "settlement", ("payment_terms", "settlement_frequency")),
    ),
    supported_settlements=CASH_SETTLEMENTS,
    required_sections=frozenset({"pricing", "settlement"}),
)

__all__ = ["SWAP_PROFILE"]
