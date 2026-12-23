"""Contractual exposure records for a resolved forward or leg.

Uses the section 21 exposure builders. Fixings already observed at the
cutoff are not reported as awaiting price.
"""

from __future__ import annotations

from dataclasses import replace

from ..exposure.basis_exposure import basis_exposures
from ..exposure.currency_exposure import currency_exposures
from ..exposure.delivery_exposure import delivery_exposures
from ..exposure.fixing_exposure import fixing_exposures
from ..exposure.quantity_exposure import quantity_exposures


def generate_exposures(state) -> tuple:
    contract, inputs = state.contract, state.inputs
    schedules = {contract.instrument.instrument_id: inputs.schedule} if inputs.schedule else None
    terms = contract.instrument.delivery_terms
    # A forward with no delivery period and no schedule (typically cash-settled
    # against a single fixing) has nothing to bucket by delivery month.
    bucketed = schedules is not None or (terms.delivery_start is not None and terms.delivery_end is not None)
    records = (
        *quantity_exposures(contract),
        *(delivery_exposures(contract, schedules=schedules, calendar=inputs.calendar) if bucketed else ()),
        *fixing_exposures(contract, determined=state.observed_fixings),
        *basis_exposures(contract),
        *currency_exposures(contract),
    )
    if state.leg_id is None:
        return records
    return tuple(replace(r, leg_id=state.leg_id) for r in records)


__all__ = ["generate_exposures"]
