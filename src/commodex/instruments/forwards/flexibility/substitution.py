"""Substituting eligible products or specifications.

Each substitute carries the contractual equivalence (how much of it replaces
one unit of the base product) and a price adjustment reference. Grade and
location substitution under the core substitution convention is handled by
:mod:`..delivery.substitutions`; this module covers product or
specification substitution, such as delivering ULSD instead of gasoil.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.allocation import QuantityConversion
from ..quantities.fixed import QuantityAmount
from .rights import ChoiceElection, ChoiceOutcome, ChoiceRight, resolve_choice

__all__ = ["ProductSubstitutionRight", "SubstituteProduct", "SubstitutionOutcome", "resolve_product_substitution"]


@dataclass(frozen=True, slots=True)
class SubstituteProduct:
    product_id: str
    specification_reference: str
    unit: str
    equivalence: Decimal = Decimal(1)
    price_adjustment_reference: str | None = None

    def __post_init__(self):
        for name in ("product_id", "specification_reference", "unit"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if Decimal(self.equivalence) <= 0:
            raise ForwardValidationError("Equivalence must be positive")


@dataclass(frozen=True, slots=True)
class ProductSubstitutionRight:
    right: ChoiceRight
    base_product: str
    substitutes: tuple[SubstituteProduct, ...]
    requires_consent: bool = False

    def __post_init__(self):
        ids = {s.product_id for s in self.substitutes}
        if set(self.right.options) != ids | {self.base_product}:
            raise ForwardValidationError("Right options must be the base product and its substitutes")

    def substitute(self, product_id: str) -> SubstituteProduct:
        for item in self.substitutes:
            if item.product_id == product_id:
                return item
        raise ForwardValidationError(f"{product_id} is not an eligible substitute")


@dataclass(frozen=True, slots=True)
class SubstitutionOutcome:
    outcome: ChoiceOutcome
    product: str | None
    substitute: SubstituteProduct | None

    def delivered_quantity(self, base_quantity: QuantityAmount) -> QuantityAmount:
        """The quantity of the elected product owed in place of ``base_quantity``."""
        if self.substitute is None:
            return base_quantity
        conversion = QuantityConversion(base_quantity.unit, self.substitute.unit, self.substitute.equivalence,
                                        self.substitute.specification_reference)
        return conversion.apply(base_quantity)


def resolve_product_substitution(right: ProductSubstitutionRight, elections: Iterable[ChoiceElection], *,
                                 as_of: datetime, consents: Iterable[str] = ()) -> SubstitutionOutcome:
    """``consents`` lists election ids the counterparty has consented to."""
    consents = set(consents)

    def check(election):
        if right.requires_consent and election.choice != right.base_product and election.election_id not in consents:
            return "the counterparty has not consented"
        return None

    outcome = resolve_choice(right.right, elections, as_of=as_of, check=check)
    product = outcome.choice
    substitute = right.substitute(product) if product and product != right.base_product else None
    return SubstitutionOutcome(outcome, product, substitute)
