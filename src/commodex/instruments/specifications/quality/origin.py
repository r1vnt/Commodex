"""Origin is independent of the delivery location."""

from ..identifiers import _text
from .enums import ComplianceStatus


def check_origin(approved, supplied):
    if supplied is None:
        return ComplianceStatus.INSUFFICIENT_INFORMATION
    if _text(supplied, "origin_id") in approved:
        return ComplianceStatus.COMPLIANT
    return ComplianceStatus.NON_COMPLIANT
