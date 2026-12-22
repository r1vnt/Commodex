"""Alternative eligible delivery characteristics: substitute grades and locations.

Substitution is checked against the core :class:`SubstitutionConvention`
(scope, approved options, consent, price adjustment). The result keeps the
original obligation and a substituted copy; the original requirement is
never overwritten. Any price differential belongs to the pricing terms.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ....core.conventions.delivery import SubstitutionOption, validate_substitution
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .physical import ForwardDeliveryObligation

__all__ = ["SubstitutionRequest", "SubstitutionResult", "apply_substitution"]


@dataclass(frozen=True, slots=True)
class SubstitutionRequest:
    requested_by: str
    requested_at: datetime
    grade_id: str | None = None
    location: str | None = None
    counterparty_consented: bool = False
    price_adjustment_supplied: bool = False

    def __post_init__(self):
        object.__setattr__(self, "requested_by", _text(self.requested_by, "requested_by"))
        if not isinstance(self.requested_at, datetime) or self.requested_at.tzinfo is None:
            raise ForwardValidationError("requested_at must be a timezone-aware datetime")
        if self.grade_id is None and self.location is None:
            raise ForwardValidationError("A substitution changes the grade, the location or both")


@dataclass(frozen=True, slots=True)
class SubstitutionResult:
    original: ForwardDeliveryObligation
    substituted: ForwardDeliveryObligation
    option: SubstitutionOption
    request: SubstitutionRequest


def apply_substitution(obligation: ForwardDeliveryObligation, request: SubstitutionRequest) -> SubstitutionResult:
    if obligation.substitution is None:
        raise ForwardValidationError("The obligation allows no substitution")
    try:
        option = validate_substitution(obligation.substitution, proposed_grade_id=request.grade_id,
                                       proposed_location_id=request.location,
                                       counterparty_consented=request.counterparty_consented,
                                       price_adjustment_supplied=request.price_adjustment_supplied)
    except ValueError as exc:
        raise ForwardValidationError(str(exc)) from exc
    substituted = replace(obligation, location=request.location or obligation.location,
                          grade_id=request.grade_id or obligation.grade_id)
    return SubstitutionResult(obligation, substituted, option, request)
