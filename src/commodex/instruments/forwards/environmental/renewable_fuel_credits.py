"""Renewable fuel credit forwards: future renewable fuel credit deliveries.

Fuel credits (RINs, LCFS credits, RTFCs and similar) carry a category, such
as a RIN D-code. The contract lists the categories it accepts; where a
scheme lets a higher category satisfy a lower obligation, the contract
states that nesting explicitly in ``also_accepted`` (nothing is inferred).
The category is read from the batch's ``category`` attribute.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ...observables.environmental.types import CertificateKind
from ...specifications.identifiers import _text
from ..commodity import references
from ..exceptions import ForwardValidationError
from .common import CertificateBatch, EnvironmentalForward

__all__ = ["RenewableFuelCreditForward"]

_FUEL_CREDITS = frozenset({CertificateKind.RIN, CertificateKind.LCFS_CREDIT, CertificateKind.RTFC})


@dataclass(frozen=True, slots=True, kw_only=True)
class RenewableFuelCreditForward(EnvironmentalForward):
    credit_kind: CertificateKind
    categories: tuple[str, ...]
    also_accepted: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self):
        EnvironmentalForward.__post_init__(self)
        kind = CertificateKind(self.credit_kind)
        if kind not in _FUEL_CREDITS and kind is not CertificateKind.CUSTOM:
            raise ForwardValidationError(f"{kind.value} is not a renewable fuel credit")
        object.__setattr__(self, "credit_kind", kind)
        categories = references(self.categories, "credit category")
        if not categories:
            raise ForwardValidationError("List the accepted credit categories")
        object.__setattr__(self, "categories", categories)
        nesting = {_text(k, "category"): references(v, "substitute category") for k, v in dict(self.also_accepted).items()}
        if stray := set(nesting) - set(categories):
            raise ForwardValidationError(f"Nesting given for unlisted categories {sorted(stray)}")
        object.__setattr__(self, "also_accepted", MappingProxyType(nesting))

    @property
    def accepted(self) -> frozenset[str]:
        extra = {c for values in self.also_accepted.values() for c in values}
        return frozenset(self.categories) | extra

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        category = batch.attributes.get("category")
        return [] if category in self.accepted else [f"credit category {category} is not accepted"]
