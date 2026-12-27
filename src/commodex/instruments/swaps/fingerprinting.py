"""Swap fingerprints: definitions, legs, periods, payments, results and economic identities.

Digests use the shared domain-separated
:class:`~commodex.instruments.base.support.Fingerprinter` over the canonical
swap serialisation, with a different domain for each kind of record, so a
leg and a period never share a digest even if their contents serialise alike.

The economic identity of a swap leaves out how it was booked (its instrument
id, version and metadata), so the same swap recorded by two systems gets the
same identity. A trade's identity is its instrument's economic identity plus
the parties and agreement, because the same terms between different parties
are a different trade.
"""

from __future__ import annotations

from dataclasses import replace

from ..base.support.fingerprints import Fingerprinter
from .base import (
    SwapInstrument,
    SwapLeg,
    SwapLegPeriod,
    SwapPackage,
    SwapProduct,
    SwapTrade,
)
from .exceptions import UnsupportedSwapTypeError
from .serialisation import dumps_value
from .settlement.netting import NetLine, NettingGroup, Payment

__all__ = ["FINGERPRINTER", "FINGERPRINT_VERSION", "economic_identity", "fingerprint_leg", "fingerprint_payment",
           "fingerprint_period", "fingerprint_result", "fingerprint_swap", "trade_identity"]

FINGERPRINT_VERSION = "1"
FINGERPRINTER = Fingerprinter("swaps", FINGERPRINT_VERSION, dumps_value)

_BOOKING = {"instrument_id": "SWAP", "version": 1, "metadata": None}


def _require(value, types, what: str):
    if not isinstance(value, types):
        raise UnsupportedSwapTypeError(f"Cannot fingerprint a {type(value).__name__} as {what}")


def fingerprint_swap(value) -> str:
    """Digest of a product, swap, trade or package, including identity, version and provenance."""
    _require(value, (SwapProduct, SwapInstrument, SwapTrade, SwapPackage), "a swap definition")
    return FINGERPRINTER.digest("definition", value)


def fingerprint_leg(leg: SwapLeg) -> str:
    _require(leg, SwapLeg, "a swap leg")
    return FINGERPRINTER.digest("leg", leg)


def fingerprint_period(period: SwapLegPeriod) -> str:
    _require(period, SwapLegPeriod, "a swap leg period")
    return FINGERPRINTER.digest("period", period)


def fingerprint_payment(payment) -> str:
    """Digest of a net payment, one of its lines, or a whole netting group."""
    _require(payment, (Payment, NetLine, NettingGroup), "a swap payment")
    return FINGERPRINTER.digest("payment", payment)


def fingerprint_result(result) -> str:
    """Digest of any swap result record (a resolved swap, period result, closeout, ...)."""
    return FINGERPRINTER.digest("result", result)


def economic_identity(instrument: SwapInstrument) -> str:
    """``SWP-`` plus 24 hex digits, from the swap's terms rather than its booking."""
    _require(instrument, SwapInstrument, "a swap")
    return FINGERPRINTER.identity("SWP", "economics", replace(instrument, **_BOOKING))


def trade_identity(trade: SwapTrade) -> str:
    """``SWT-`` plus 24 hex digits: the economics, the parties and the agreement, not the trade id or metadata."""
    _require(trade, SwapTrade, "a swap trade")
    economics = replace(trade.instrument, **_BOOKING)
    parties = sorted((str(role), dumps_value(party)) for role, party in trade.parties.items())
    return FINGERPRINTER.identity("SWT", "trade", (economic_identity(economics), parties,
                                                   dumps_value(trade.agreement), dumps_value(trade.cleared_with)))
