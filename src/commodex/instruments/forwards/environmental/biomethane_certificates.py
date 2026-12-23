"""Biomethane certificate forwards: future biomethane-related attribute transfers.

Biomethane certificates are counted in energy. The contract may restrict
feedstocks, injection countries, production facilities and the chain of
custody model (mass balance or book and claim), read from the batch's
``feedstock``, ``country``, ``facility`` and ``chain_of_custody`` attributes.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..commodity import is_energy, references
from .common import CertificateBatch, EnvironmentalForward

__all__ = ["BiomethaneCertificateForward", "ChainOfCustody"]


class ChainOfCustody(StrEnum):
    MASS_BALANCE = "mass_balance"
    BOOK_AND_CLAIM = "book_and_claim"


@dataclass(frozen=True, slots=True, kw_only=True)
class BiomethaneCertificateForward(EnvironmentalForward):
    chain_of_custody: ChainOfCustody
    feedstocks: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    facilities: tuple[str, ...] = ()

    def __post_init__(self):
        EnvironmentalForward.__post_init__(self)
        object.__setattr__(self, "chain_of_custody", ChainOfCustody(self.chain_of_custody))
        for name in ("feedstocks", "countries", "facilities"):
            object.__setattr__(self, name, references(getattr(self, name), name))
        self.require_quantity_unit(is_energy, "an energy quantity")

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        found = []
        for name, allowed in (("feedstock", self.feedstocks), ("country", self.countries),
                              ("facility", self.facilities)):
            value = batch.attributes.get(name)
            if allowed and value not in allowed:
                found.append(f"{name} {value} is not eligible")
        custody = batch.attributes.get("chain_of_custody")
        if custody != self.chain_of_custody.value:
            found.append(f"chain of custody {custody} is not {self.chain_of_custody.value}")
        return found
