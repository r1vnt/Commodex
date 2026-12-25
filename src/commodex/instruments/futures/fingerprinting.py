"""Futures fingerprints: definitions, results and economic identities.

Digests use the shared domain-separated
:class:`~commodex.instruments.base.support.Fingerprinter` over the canonical
futures serialisation. The economic identity of a listed contract leaves out
how it was booked (its instrument id, version and metadata), so the same
listed contract recorded by two systems gets the same identity.
"""

from __future__ import annotations

from dataclasses import replace

from ..base.support.fingerprints import Fingerprinter
from .base import FuturesInstrument, FuturesProduct, FuturesTrade
from .exceptions import UnsupportedFuturesTypeError
from .serialisation import dumps_value

__all__ = ["FINGERPRINTER", "FINGERPRINT_VERSION", "economic_identity", "fingerprint_future", "fingerprint_result"]

FINGERPRINT_VERSION = "1"
FINGERPRINTER = Fingerprinter("futures", FINGERPRINT_VERSION, dumps_value)

_BOOKING = {"instrument_id": "FUTURE", "version": 1, "metadata": None}


def fingerprint_future(value) -> str:
    """Digest of a product, listed contract or trade, including identity, version and provenance."""
    if not isinstance(value, (FuturesProduct, FuturesInstrument, FuturesTrade)):
        raise UnsupportedFuturesTypeError(f"Cannot fingerprint a {type(value).__name__} as a future")
    return FINGERPRINTER.digest("definition", value)


def fingerprint_result(result) -> str:
    """Digest of any futures result record (a settlement chain, expiry report, cascade plan, ...)."""
    return FINGERPRINTER.digest("result", result)


def economic_identity(instrument: FuturesInstrument) -> str:
    """``FUT-`` plus 24 hex digits, from the contract's terms rather than its booking."""
    if not isinstance(instrument, FuturesInstrument):
        raise UnsupportedFuturesTypeError("An economic identity is defined for listed futures contracts")
    return FINGERPRINTER.identity("FUT", "economics", replace(instrument, **_BOOKING))
