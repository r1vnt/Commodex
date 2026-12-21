"""Versioned SHA-256 digests of canonical spot definitions and resolved outcomes."""

from hashlib import sha256

from .base import SpotInstrument, SpotProduct, SpotTrade
from .contracts import SpotContract
from .results import ResolvedSpotInstrument


def _digest(kind, value):
    from .serialisation import to_json

    domain = f"commodex.spot/{kind}/1".encode("ascii")
    return sha256(domain + b"\0" + to_json(value).encode("utf-8")).hexdigest()


def fingerprint_spot(value):
    """Include all contractual terms, identity, version and provenance."""
    if not isinstance(value, (SpotProduct, SpotInstrument, SpotContract, SpotTrade)):
        raise TypeError("Expected a spot definition or execution")
    return _digest("definition", value)


def fingerprint_calculation(result: ResolvedSpotInstrument):
    """Include the knowledge cutoff, selected observations, outcomes and diagnostics."""
    if not isinstance(result, ResolvedSpotInstrument):
        raise TypeError("Expected a resolved spot instrument")
    return _digest("calculation", result)
