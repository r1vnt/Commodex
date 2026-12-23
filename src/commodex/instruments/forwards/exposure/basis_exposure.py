"""References to applicable benchmark differentials.

A basis or spread price (``receive`` minus ``pay``, as built by
:func:`~..pricing.basis.basis_price` and the freight route differentials)
produces one record per pair of distinct benchmarks: ``pricing_reference``
is the leg received and ``counter_reference`` the leg paid. A price formula
over several benchmarks whose sides the contract terms do not name is
reported with no counter reference and a note, so a consumer can supply the
sides. Nothing here measures basis risk.
"""

from __future__ import annotations

from ..pricing.formula import fixing_sources
from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
    price_terms,
)

__all__ = ["basis_exposures"]


def basis_exposures(items) -> tuple[ForwardExposure, ...]:
    result = []
    for leg_id, contract in contract_legs(items):
        sides: dict[str, set] = {"receive": set(), "pay": set(), "": set()}
        for fixing, _ in fixing_sources(price_terms(contract)):
            role = fixing.name.split(":", 1)[0] if ":" in fixing.name else ""
            sides.get(role, sides[""]).add(fixing.reference)
        fields = base_fields(contract, leg_id)
        quantity = contracted(contract)
        status = CalculationStatus.DETERMINED if quantity is not None else CalculationStatus.UNDETERMINED
        key = lambda r: r.observable_id
        for receive in sorted(sides["receive"], key=key):
            for pay in sorted(sides["pay"] - {receive}, key=key):
                result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.BASIS, quantity=quantity,
                                              pricing_reference=receive, counter_reference=pay,
                                              calculation_status=status))
        unnamed = sides[""]
        if not sides["receive"] and not sides["pay"] and len(unnamed) > 1:
            for reference in sorted(unnamed, key=key):
                result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.BASIS, quantity=quantity,
                                              pricing_reference=reference, calculation_status=status,
                                              notes=("multi-benchmark price; sides not named in the terms",)))
    return tuple(result)
