"""Commodity option instrument structure profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

OPTION_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.OPTION",
    instrument_family="option",
    default_instrument_type=InstrumentType.OPTION,
    description="Commodity option structure (underlying, exercise style, strike quotation, exercise outcome).",
    attributes=(
        ("underlying", "Underlying future, spot, swap, or index reference", "underlying", ("underlying_reference", "benchmark_id")),
        ("exercise_style", "American, European, Bermudan, or Asian exercise style", "lifecycle", ("exercise",)),
        ("strike_quotation", "Strike quotation basis, scale, and strike tick rules", "quotation", ("strike_tick", "strike_scale")),
        ("exercise_outcome", "Cash payoff, physical obligation, or futures position creation", "settlement", ("settlement_type", "method")),
    ),
    required_sections=frozenset({"underlying", "quotation", "lifecycle", "settlement"}),
)

__all__ = ["OPTION_PROFILE"]
