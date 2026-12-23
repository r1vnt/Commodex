"""Quantities awaiting price determination.

For each contract leg, the price-determining terms (the settlement
reference of a cash-settled forward, otherwise the pricing terms) are read
for their benchmark fixings. Each fixing carries its contractual share of
the contracted quantity: its averaging weight for an average-price rule
(equal, volume, duration or explicit weights, as the terms define them), an
equal share otherwise. ``determined`` lists fixings already observed, so the
remaining records are what still awaits pricing. A fixed-price contract
produces no fixing exposure.
"""

from __future__ import annotations

from collections.abc import Iterable
from fractions import Fraction

from ..exceptions import ForwardValidationError
from ..pricing.averaging import weighted_fixings
from ..pricing.formula import get_fixings
from ..quantities.fixed import QuantityAmount
from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
    price_terms,
)

__all__ = ["awaiting_price", "fixing_exposures"]


def _weights(terms, fixings) -> dict[str, Fraction]:
    """Averaging weights by fixing name, or equal weights when the rule is not an average."""
    if terms.parameters.get("pricing_method") == "average":
        try:
            return {f.name: Fraction(w) for f, w in weighted_fixings(terms)}
        except ForwardValidationError:
            pass
    return {f.name: Fraction(1) for f in fixings}


def fixing_exposures(items, *, determined: Iterable[str] = ()) -> tuple[ForwardExposure, ...]:
    known = set(determined)
    result = []
    for leg_id, contract in contract_legs(items):
        fixings = get_fixings(price_terms(contract))
        if not fixings:
            continue
        quantity = contracted(contract)
        fields = base_fields(contract, leg_id)
        weights = _weights(price_terms(contract), fixings)
        total = sum(weights.values(), Fraction(0))
        for fixing in fixings:
            share = None
            if quantity is not None:
                share = QuantityAmount.from_fraction(quantity.exact * weights[fixing.name] / total, quantity.unit)
            status = CalculationStatus.DETERMINED if fixing.name in known else CalculationStatus.UNDETERMINED
            result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.FIXING, quantity=share,
                                          pricing_reference=fixing.reference,
                                          fixing_date=fixing.key.observation_date, calculation_status=status,
                                          notes=(fixing.name,)))
    return tuple(result)


def awaiting_price(exposures: Iterable[ForwardExposure]) -> tuple[ForwardExposure, ...]:
    return tuple(e for e in exposures if e.exposure_type is ForwardExposureType.FIXING
                 and e.calculation_status is CalculationStatus.UNDETERMINED)
