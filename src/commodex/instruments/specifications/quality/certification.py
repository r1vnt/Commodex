"""Check supplied certificate IDs without inferring authenticity."""

from .._common import _members
from ..identifiers import _text
from .enums import ComplianceStatus


def check_certifications(required, supplied):
    if supplied is None:
        return ComplianceStatus.INSUFFICIENT_INFORMATION
    ids = _members(supplied, lambda value: _text(value, "certification_id"))
    return ComplianceStatus.COMPLIANT if set(required) <= set(ids) else ComplianceStatus.NON_COMPLIANT
