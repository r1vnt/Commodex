"""Multi-commodity basket instrument structure profile."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

BASKET_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.BASKET",
    instrument_family="basket",
    default_instrument_type=InstrumentType.STRUCTURED,
    allowed_instrument_types=frozenset(
        {InstrumentType.STRUCTURED, InstrumentType.SWAP, InstrumentType.OPTION, InstrumentType.CUSTOM}
    ),
    description="Weighted multi-commodity basket structure (components, weights, rebalancing reference).",
    attributes=(
        ("components", "Underlying commodity or index constituents of the basket", "underlying", ("constituents", "legs")),
        ("weights", "Explicit constituent weightings", "underlying", ("component_weights",)),
        ("rebalancing_reference", "Rebalancing schedule or rule reference (or static marker)", "underlying", ("rebalancing_rule", "rebalance_frequency")),
    ),
    required_sections=frozenset({"underlying", "settlement"}),
)

__all__ = ["BASKET_PROFILE"]
