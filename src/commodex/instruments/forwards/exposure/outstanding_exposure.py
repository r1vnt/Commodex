"""Remaining contractual commitments following fulfilment.

Delivery, payment and currency conversion are reported separately, so a
fully delivered physical forward shows no outstanding delivery but can
still show an unsettled invoice and its FX conversion. Delivered quantity,
invoiced and paid amounts are supplied (for example from the delivery and
settlement ledgers); nothing is inferred from dates.
"""

from __future__ import annotations

from ...cashflows.money import Money
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
)

__all__ = ["outstanding_exposures"]


def outstanding_exposures(item, *, delivered: QuantityAmount | None = None, invoiced: Money | None = None,
                          paid: Money | None = None, fx_settled: bool = False) -> tuple[ForwardExposure, ...]:
    """Outstanding delivery, unsettled payment and unsettled FX for one contract."""
    legs = list(contract_legs(item))
    if len(legs) != 1:
        raise ForwardValidationError("Report outstanding exposure one contract at a time")
    leg_id, contract = legs[0]
    fields = base_fields(contract, leg_id)
    result = []
    quantity = contracted(contract)
    if not contract.financial:
        if quantity is None:
            result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.OUTSTANDING_DELIVERY,
                                          calculation_status=CalculationStatus.UNDETERMINED))
        else:
            done = QuantityAmount.zero(quantity.unit) if delivered is None else delivered.to(quantity.unit)
            if done.exact > quantity.exact:
                raise ForwardValidationError("Delivered quantity exceeds the contracted quantity")
            remaining = quantity - done
            if not remaining.is_zero():
                status = CalculationStatus.DETERMINED if done.is_zero() else CalculationStatus.PARTIALLY_DETERMINED
                result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.OUTSTANDING_DELIVERY,
                                              quantity=remaining, calculation_status=status))
    if invoiced is not None:
        settled = paid.amount if paid is not None else 0
        if paid is not None and paid.currency != invoiced.currency:
            raise ForwardValidationError("Payments must be in the invoice currency")
        due = invoiced.amount - settled
        # Amounts are signed (owed by the buyer); a negative invoice is owed by the seller.
        # Payments must go the invoice's way and cannot exceed it.
        if (invoiced.amount >= 0 and (settled < 0 or due < 0)) or (invoiced.amount < 0 and (settled > 0 or due > 0)):
            raise ForwardValidationError("Payments exceed the invoiced amount or run against it")
        if due:
            money = Money(amount=due, currency=invoiced.currency)
            result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.UNSETTLED_PAYMENT, amount=money,
                                          calculation_status=CalculationStatus.DETERMINED))
            if fields["settlement_currency"] != fields["quotation_currency"] and not fx_settled:
                result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.FX_SETTLEMENT, amount=money,
                                              calculation_status=CalculationStatus.DETERMINED,
                                              notes=("conversion of the unsettled invoice",)))
    return tuple(result)
