"""Multi-leg commodity spread instrument structure profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

SPREAD_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.SPREAD",
    instrument_family="spread",
    default_instrument_type=InstrumentType.SPREAD,
    description="Commodity spread structure (calendar, location, crack, spark, dark, crush, basis spreads).",
    attributes=(
        ("leg_references", "Referenced component instrument or benchmark legs", "underlying", ("legs", "components")),
        ("signs", "Directional leg signs (+1 / -1)", "underlying", ("leg_signs",)),
        ("ratios", "Leg quantity or unit conversion ratios", "underlying", ("leg_ratios", "weights")),
        ("quotation_basis", "Net spread quotation basis and display convention", "quotation", ("spread_quotation",)),
    ),
    required_sections=frozenset({"underlying", "quotation", "settlement"}),
)

__all__ = ["SPREAD_PROFILE"]
