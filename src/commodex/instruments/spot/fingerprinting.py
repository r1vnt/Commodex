"""Versioned SHA-256 digests of canonical spot definitions and resolved outcomes."""

from ..base.support.fingerprints import Fingerprinter
from .base import SpotInstrument, SpotProduct, SpotTrade
from .contracts import SpotContract
from .results import ResolvedSpotInstrument


def _dumps(value) -> str:
    from .serialisation import to_json

    return to_json(value)


FINGERPRINTER = Fingerprinter("spot", "1", _dumps)
_digest = FINGERPRINTER.digest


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
