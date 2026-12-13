"""Structured commodity instrument profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

STRUCTURED_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.STRUCTURED",
    instrument_family="structured",
    default_instrument_type=InstrumentType.STRUCTURED,
    allowed_instrument_types=frozenset({InstrumentType.STRUCTURED, InstrumentType.CUSTOM}),
    description="Structured commodity instrument referencing a registered payoff or contractual structure.",
    attributes=(
        ("payoff_structure_reference", "Registered payoff implementation or contractual structure identifier", "pricing", ("formula_id", "structure_id", "convention_id")),
        ("underlying", "Referenced underlying commodities, benchmarks, or baskets", "underlying", ("components", "benchmark_id")),
        ("settlement", "Redemption or periodic settlement rules", "settlement", ("settlement_type",)),
    ),
    required_sections=frozenset({"settlement"}),
)

__all__ = ["STRUCTURED_PROFILE"]
