"""Check both contractual substitution permissions and live target eligibility."""

from ....core.conventions.delivery import (
    SubstitutionConvention, SubstitutionOption, SubstitutionScope, validate_substitution,
)
from .._common import SpecificationContext
from ..identifiers import GradeId, LocationId


def validate_location_substitution(
    specification, proposed_location_id, registry, context=SpecificationContext(), *,
    proposed_grade_id=None, counterparty_consented=False, price_adjustment_supplied=False,
) -> SubstitutionOption:
    """Context describes the proposed delivery. Consent is never inferred."""
    if specification.substitution is None:
        raise ValueError("No substitution terms supplied")
    proposed = LocationId(proposed_location_id)
    if proposed_grade_id is not None:
        proposed_grade_id = GradeId(proposed_grade_id)
        if context.grade_id not in (None, proposed_grade_id):
            raise ValueError("Proposed grade conflicts with delivery context")
    if type(counterparty_consented) is not bool or type(price_adjustment_supplied) is not bool:
        raise TypeError("Consent and price adjustment flags must be boolean")
    if not specification.eligible_locations.is_eligible(proposed, registry, context):
        raise ValueError("Proposed delivery location is ineligible")
    return validate_substitution(
        specification.substitution, proposed_location_id=proposed,
        proposed_grade_id=proposed_grade_id, counterparty_consented=counterparty_consented,
        price_adjustment_supplied=price_adjustment_supplied,
    )


__all__ = [
    "SubstitutionConvention", "SubstitutionOption", "SubstitutionScope",
    "validate_location_substitution",
]
