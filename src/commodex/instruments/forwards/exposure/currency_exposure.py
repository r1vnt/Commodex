"""Quotation, payment and settlement currency commitments.

Each contract leg gives a currency commitment in its quotation currency:
the consideration ``Q x K`` when the price is fixed (for a cash-settled
forward, the fixed leg), otherwise undetermined. When settlement is in
another currency an FX settlement record is added, so the conversion
commitment is separately identifiable. Nothing here measures FX risk.

Amounts are signed (owed by the buyer to the seller). A negative contract
price gives a negative amount, paid by the seller; such records also carry
:data:`NEGATIVE_PRICE_NOTE`.
"""

from __future__ import annotations

from decimal import Decimal

from ...cashflows.money import Money
from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
)

__all__ = ["NEGATIVE_PRICE_NOTE", "currency_exposures"]

NEGATIVE_PRICE_NOTE = "negative contract price: the consideration flows from the seller to the buyer"


def currency_exposures(items) -> tuple[ForwardExposure, ...]:
    result = []
    for leg_id, contract in contract_legs(items):
        fields = base_fields(contract, leg_id)
        terms = contract.instrument.pricing_terms
        quantity = contracted(contract)
        amount, status, reversed_flow = None, CalculationStatus.UNDETERMINED, False
        if quantity is not None and terms.fixed_price is not None and terms.currency:
            value = quantity.magnitude * Decimal(str(terms.fixed_price))
            reversed_flow = value < 0
            amount = Money(amount=value, currency=terms.currency)
            status = CalculationStatus.DETERMINED
        flow = (NEGATIVE_PRICE_NOTE,) if reversed_flow else ()
        note = "fixed leg of a cash-settled forward" if contract.financial else "contract consideration"
        result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.CURRENCY, quantity=quantity,
                                      amount=amount, calculation_status=status, notes=(note, *flow)))
        if fields["settlement_currency"] != fields["quotation_currency"]:
            result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.FX_SETTLEMENT, amount=amount,
                                          calculation_status=status,
                                          notes=((f"converted from {fields['quotation_currency']} to "
                                                 f"{fields['settlement_currency']}"), *flow)))
    return tuple(result)
