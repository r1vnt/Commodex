"""Domain-separated SHA-256 fingerprints, shared by every instrument family.

A digest is SHA-256 over ``commodex.<family>/<kind>/<version>``, a zero byte
and the family's canonical serialised text. The domain string keeps
different kinds of fingerprint (a definition, a result, an economic
identity) from ever colliding, and lets a family change its canonical form
by bumping the version.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

from ..exceptions import InstrumentValidationError

__all__ = ["Fingerprinter", "domain_digest"]


def domain_digest(family: str, kind: str, version: str, text: str) -> str:
    domain = f"commodex.{family}/{kind}/{version}".encode("ascii")
    return sha256(domain + b"\0" + text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Fingerprinter:
    """One family's fingerprints. ``dumps`` returns the canonical text of a value."""

    family: str
    version: str
    dumps: Callable[[object], str]

    def __post_init__(self):
        if not self.family or not self.version or not callable(self.dumps):
            raise InstrumentValidationError("A fingerprinter needs a family, a version and a serialiser")

    def digest(self, kind: str, value) -> str:
        return domain_digest(self.family, kind, self.version, self.dumps(value))

    def identity(self, prefix: str, kind: str, value, *, length: int = 24) -> str:
        """``prefix-`` plus the first ``length`` hex digits, upper case: a stable short identity."""
        return f"{prefix}-{self.digest(kind, value)[:length].upper()}"
