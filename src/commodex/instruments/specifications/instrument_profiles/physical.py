"""Physical commodity supply/cargo contract structure profile."""

from __future__ import annotations

from ..commodity_profiles.base import PHYSICAL_SETTLEMENTS
from ..enums import CommoditySector, InstrumentType
from .base import InstrumentProfile, make_instrument_profile

PHYSICAL_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.PHYSICAL",
    instrument_family="physical",
    default_instrument_type=InstrumentType.FORWARD,
    allowed_instrument_types=frozenset({InstrumentType.SPOT, InstrumentType.FORWARD, InstrumentType.CUSTOM}),
    description="Physical commodity commercial contract (grade, quantity, delivery and payment terms).",
    attributes=(
        ("grade", "Contractual commodity grade or quality specification", "quality", ("grade_id", "purity", "quality_classification")),
        ("quantity", "Contractual delivered quantity and tolerance basis", "quantity", ("lot_size", "cargo_quantity")),
        ("delivery", "Delivery location, mechanism, Incoterm/bilateral terms, and window", "delivery", ("delivery_terms", "delivery_location")),
        ("payment", "Commercial invoicing and payment terms", "contractual", ("payment_terms",)),
    ),
    supported_settlements=PHYSICAL_SETTLEMENTS,
    disallowed_sectors=frozenset({CommoditySector.WEATHER}),
    required_sections=frozenset({"quantity", "delivery", "settlement"}),
)

__all__ = ["PHYSICAL_PROFILE"]
