"""Build delivery independently of price or payment availability."""

from ..exceptions import MissingSpotInputError, SpotValidationError
from ..settlement.physical import settlement_delivery


def resolve_delivery(contract, *, delivery_id, conditions, delivery_options, existing):
    if existing is not None:
        if existing.contract != contract:
            raise SpotValidationError("Settlement belongs to another contract or date resolution")
        if conditions and conditions != existing.conditions:
            raise SpotValidationError("Conflicting settlement conditions")
        return existing.delivery
    if contract.quantity is None:
        raise MissingSpotInputError("contract_quantity")
    return settlement_delivery(contract, delivery_id=delivery_id, **delivery_options)
