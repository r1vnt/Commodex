"""Registry entitlement contract structure profile (allowances, certificates, water rights)."""

from __future__ import annotations

from ..enums import InstrumentType
from .base import InstrumentProfile, make_instrument_profile

ENTITLEMENT_PROFILE: InstrumentProfile = make_instrument_profile(
    profile_id="INSTRUMENT.ENTITLEMENT",
    instrument_family="entitlement",
    default_instrument_type=InstrumentType.SPOT,
    allowed_instrument_types=frozenset(
        {InstrumentType.SPOT, InstrumentType.FORWARD, InstrumentType.FUTURE, InstrumentType.SWAP, InstrumentType.OPTION, InstrumentType.CUSTOM}
    ),
    description="Registry-tracked commodity entitlement structure (registry, eligibility, transfer mechanism).",
    attributes=(
        ("registry", "Authoritative electronic registry identifier", "delivery", ("registry_id", "delivery_location")),
        ("eligibility", "Scheme, vintage, or entitlement eligibility criteria", "regulatory", ("scheme", "scheme_id", "entitlement_type")),
        ("transfer_mechanism", "Book/registry account transfer or retirement discharge mechanism", "delivery", ("delivery_mechanism", "delivery_or_allocation")),
    ),
    required_sections=frozenset({"delivery", "settlement"}),
)

__all__ = ["ENTITLEMENT_PROFILE"]
