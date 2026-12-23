"""Contracted quantity exposure.

One record per contract (or structure leg) with the contracted total. A
quantity that is not fixed by the contract (nominated, variable, metered)
is reported as undetermined rather than guessed.
"""

from __future__ import annotations

from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
)

__all__ = ["quantity_exposures"]


def quantity_exposures(items) -> tuple[ForwardExposure, ...]:
    result = []
    for leg_id, contract in contract_legs(items):
        quantity = contracted(contract)
        status = CalculationStatus.DETERMINED if quantity is not None else CalculationStatus.UNDETERMINED
        notes = () if quantity is not None else ("the contract does not fix a total quantity",)
        result.append(ForwardExposure(exposure_type=ForwardExposureType.QUANTITY, quantity=quantity,
                                      calculation_status=status, notes=notes, **base_fields(contract, leg_id)))
    return tuple(result)
