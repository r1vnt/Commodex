"""Stable identities and deterministic fingerprints (section 28).

* :func:`fingerprint_forward` digests everything about a definition, contract,
  structure or sector forward: identity, version, terms and provenance.
* :func:`fingerprint_result` digests a resolution: the knowledge time, every
  component outcome, the obligations, cashflows, exposures and diagnostics.
  Resolving the same forward under the same context always gives the same
  result fingerprint, which is how batch equivalence is checked.
* :func:`economic_identity` is a stable identifier for the *economics* only:
  two bookings of the same commitment get the same identity even when their
  booking identifiers, versions or metadata differ.

Digests use the shared domain-separated
:class:`~commodex.instruments.base.support.Fingerprinter` over the canonical
serialised text, so different kinds of fingerprint never collide.
"""

from __future__ import annotations

from dataclasses import replace

from ..base.support.fingerprints import Fingerprinter
from .base import ForwardInstrument
from .exceptions import UnsupportedForwardTypeError

__all__ = ["BOOKING_FIELDS", "FINGERPRINTER", "FINGERPRINT_VERSION", "economic_identity", "fingerprint_forward", "fingerprint_result"]

FINGERPRINT_VERSION = "1"


def _dumps(value) -> str:
    from .serialisation import dumps_value

    return dumps_value(value)


FINGERPRINTER = Fingerprinter("forwards", FINGERPRINT_VERSION, _dumps)
_digest = FINGERPRINTER.digest


def fingerprint_forward(value) -> str:
    """Digest of a forward definition, contract, structure, leg or sector forward, including provenance."""
    from .contracts.outright import ForwardContract
    from .structures.multi_leg import ForwardStructure, StructureLeg

    if not isinstance(value, (ForwardInstrument, ForwardContract, ForwardStructure, StructureLeg)) and not (
            isinstance(getattr(value, "contract", None), ForwardContract)):
        raise UnsupportedForwardTypeError(f"Cannot fingerprint a {type(value).__name__} as a forward")
    return _digest("definition", value)


def fingerprint_result(result) -> str:
    """Digest of a resolution, including its knowledge time and diagnostics."""
    from .results.resolved_forward import ForwardResolution, ResolvedStructure

    if not isinstance(result, (ForwardResolution, ResolvedStructure)):
        raise UnsupportedForwardTypeError(f"Cannot fingerprint a {type(result).__name__} as a resolution")
    return _digest("result", result)


# Booking fields left out of an economic identity by default, and the neutral value each is replaced with.
BOOKING_FIELDS = {"instrument_id": "FORWARD", "contract_id": None, "product_id": None, "version": 1,
                  "metadata": None}


def economic_identity(item, *, ignore: tuple[str, ...] | None = None, include: tuple[str, ...] = ()) -> str:
    """``FWD-`` plus 24 hex digits, derived from what is owed, not from how it was booked.

    ``item`` is a forward definition or a contract. For a contract the
    direction, any financial settlement reference, FX method, price-setting
    date, delivery window, choices, condition and advance payment count too,
    so the two sides of one trade get different identities.

    By default the booking fields in :data:`BOOKING_FIELDS` are left out.
    ``ignore`` replaces that list (any of those fields); ``include`` puts some
    of them back, e.g. ``include=("product_id",)`` when two products with
    identical terms must stay distinct.
    """
    from .contracts.outright import ForwardContract

    contract = item if isinstance(item, ForwardContract) else None
    instrument = contract.instrument if contract is not None else item
    if not isinstance(instrument, ForwardInstrument):
        raise UnsupportedForwardTypeError("An economic identity is defined for forward definitions and contracts")
    left_out = tuple(BOOKING_FIELDS) if ignore is None else tuple(ignore)
    unknown = set(left_out) - set(BOOKING_FIELDS)
    if unknown:
        raise UnsupportedForwardTypeError(f"Only booking fields can be ignored, not {sorted(unknown)}")
    bare = replace(instrument, **{name: BOOKING_FIELDS[name] for name in left_out if name not in include})
    value = bare if contract is None else replace(contract, instrument=bare)
    return FINGERPRINTER.identity("FWD", "economics" if contract is None else "economics-contract", value)
