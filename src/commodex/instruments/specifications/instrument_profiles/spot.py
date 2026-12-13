"""Spot instrument structure profile."""

from __future__ import annotations

from ..enums import CommoditySector, InstrumentType
from .base import InstrumentProfile, make_instrument_profile

SPOT_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.SPOT",
    instrument_family="spot",
    default_instrument_type=InstrumentType.SPOT,
    description="Spot commodity transaction structure (delivery lag, quotation, quantity, settlement).",
    attributes=(
        ("delivery_lag", "Spot settlement or physical delivery lag (e.g. T+2, prompt)", "settlement", ("settlement_lag_days", "spot_lag")),
        ("quotation", "Quotation currency, unit, and basis", "quotation", ()),
        ("quantity", "Contractual spot quantity specification", "quantity", ("lot_size",)),
        ("settlement", "Cash or physical spot discharge terms", "settlement", ("settlement_type",)),
    ),
    disallowed_sectors=frozenset({CommoditySector.WEATHER}),
    required_sections=frozenset({"quotation", "quantity", "settlement"}),
)

__all__ = ["SPOT_PROFILE"]
