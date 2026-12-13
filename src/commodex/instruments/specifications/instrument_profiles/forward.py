"""Forward instrument structure profile."""

from __future__ import annotations

from ..enums import InstrumentType, SettlementType
from .base import InstrumentProfile, make_instrument_profile

FORWARD_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.FORWARD",
    instrument_family="forward",
    default_instrument_type=InstrumentType.FORWARD,
    description="Bilateral or cleared commodity forward structure (maturity, underlying, delivery or settlement).",
    attributes=(
        ("maturity", "Forward maturity, delivery window, or expiry definition", "lifecycle", ("expiry", "delivery_period", "maturity_date")),
        ("underlying", "Referenced underlying commodity, grade, or benchmark", "underlying", ("benchmark_id", "commodity_id")),
        ("settlement", "Delivery or financial settlement convention", "settlement", ("delivery", "settlement_type")),
    ),
    required_sections=frozenset({"lifecycle", "settlement"}),
    required_sections_by_settlement={
        SettlementType.PHYSICAL: frozenset({"delivery"}),
    },
)

__all__ = ["FORWARD_PROFILE"]
