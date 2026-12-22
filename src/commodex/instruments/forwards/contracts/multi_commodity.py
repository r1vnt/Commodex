"""Independent physical and monetary commitments across commodities."""

from ..exceptions import ForwardValidationError
from .multi_period import ForwardPackage


def multi_commodity(package_id, commitments):
    package = ForwardPackage(package_id=package_id, commitments=commitments)
    if len({c.instrument.commodity.commodity_id for c in package.commitments}) < 2:
        raise ForwardValidationError("Expected multiple commodities")
    return package
