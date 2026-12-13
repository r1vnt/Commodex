"""Select an explicit replacement product specification and version."""

from ...specifications.types import SpecificationReference
from .types import Amendment, AmendmentKind


def replace_product(event_ids, reference: SpecificationReference, **details):
    if not isinstance(reference, SpecificationReference) or not reference.version:
        raise ValueError("Expected a versioned specification reference")
    return Amendment(kind=AmendmentKind.PRODUCT_REPLACEMENT, event_ids=event_ids,
                     changes={"specification_id": str(reference.specification_id),
                              "specification_version": str(reference.version)}, **details)
