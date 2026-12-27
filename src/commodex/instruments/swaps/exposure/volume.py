"""Remaining volume by leg and period (section 16).

Swap exposure is contractual: what each leg period still commits the
parties to. Nothing here calculates delta, present value or a hedge ratio.

Each record is signed from one party's point of view (``perspective``, a
role of the swap): positive when that party receives the leg's amount,
negative when it pays. A fixed leg and a floating leg on the same volume
are separate records; nothing nets them.

A production-linked volume is unknown until output is reported. With a
supplied forecast it is reported as ``EXPECTED``; once reported, as
``ACTUAL``. Contracted volumes are ``CONTRACTED``. A money notional has no
physical quantity, so it gives no volume record.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...base.parties import PartyRole
from ..base import SwapInstrument, SwapLeg, SwapLegPeriod
from ..enums import PeriodDeterminationState, QuantityKind
from ..exceptions import SwapValidationError
from ..legs.base import LegInputs, period_quantity, volume_key
from ..pricing.common_pricing import pricing_inputs
from ..settlement.determination import PeriodStatus, determine_periods

__all__ = [
    "QuantityBasis",
    "VolumeExposure",
    "leg_sign",
    "period_volume",
    "remaining_volumes",
]

_SETTLED = (PeriodDeterminationState.DETERMINED, PeriodDeterminationState.REVISED)


class QuantityBasis(StrEnum):
    CONTRACTED = "contracted"  # stated in the contract (constant, scheduled or rate-based)
    ACTUAL = "actual"  # reported production
    EXPECTED = "expected"  # a supplied forecast of production; not a contractual volume
    UNKNOWN = "unknown"  # production not yet reported and no forecast supplied


def leg_sign(leg: SwapLeg, perspective: PartyRole | str) -> int:
    """+1 when ``perspective`` receives the leg's amount, -1 when it pays it."""
    role = PartyRole(perspective)
    if leg.receiver == role:
        return 1
    if leg.payer == role:
        return -1
    raise SwapValidationError(f"{role.value} neither pays nor receives leg {leg.leg_id}")


def period_volume(leg: SwapLeg, period: SwapLegPeriod, inputs: LegInputs, *,
                  expected_volumes: Mapping[str, object] | None = None) -> tuple[Decimal | None, QuantityBasis]:
    """A leg period's volume and what it rests on.

    ``expected_volumes`` holds forecasts keyed like ``LegInputs.volumes``
    (:func:`..legs.base.volume_key`); a forecast is used only while the
    actual output is unreported, and is marked as expected.
    """
    rule = leg.quantity_rule
    if rule.kind is not QuantityKind.PRODUCTION_LINKED:
        quantity, _ = period_quantity(leg, period, inputs)
        return quantity, QuantityBasis.CONTRACTED
    quantity, _ = period_quantity(leg, period, inputs)
    if quantity is not None:
        return quantity, QuantityBasis.ACTUAL
    key = volume_key(rule.production_key, period.accrual_start, period.accrual_end)
    forecast = (expected_volumes or {}).get(key)
    if forecast is None:
        return None, QuantityBasis.UNKNOWN
    share = period_share(leg, period)
    return Decimal(str(forecast)) * share, QuantityBasis.EXPECTED


def period_share(leg: SwapLeg, period: SwapLegPeriod) -> Decimal:
    rule = leg.quantity_rule
    for volume in rule.schedule:
        if volume.period_start == period.accrual_start and volume.share is not None:
            return volume.share
    return rule.share


@dataclass(frozen=True, slots=True, kw_only=True)
class VolumeExposure:
    """One leg period's remaining volume, signed from ``perspective``'s side."""

    instrument_id: str
    leg_id: str
    period_id: str
    perspective: str
    leg_kind: str
    commodity_id: str | None
    benchmark_ids: tuple[str, ...]
    quantity: Decimal | None  # signed; None while a production-linked volume is unknown
    unit: str
    basis: QuantityBasis
    calculation_start: date
    calculation_end: date
    pricing_start: date | None
    pricing_end: date | None
    payment_date: date

    @property
    def exposure_id(self) -> str:
        return f"{self.instrument_id}:{self.leg_id}:{self.period_id}:volume"


def remaining_volumes(instrument: SwapInstrument, *, as_of: date, perspective: PartyRole | str,
                      inputs: LegInputs | None = None, expected_volumes: Mapping[str, object] | None = None,
                      statuses: tuple[PeriodStatus, ...] | None = None,
                      calendar=None) -> tuple[VolumeExposure, ...]:
    """The volume of every leg period still running or undetermined at ``as_of``, leg by leg in schedule order.

    A period remains while its calculation period has not ended, or while
    its amount is not yet determined (an unreported production volume, a
    missing fixing). An ended, determined period drops out: its payment may
    still be owed, which :mod:`.outstanding` reports as currency and credit
    exposure. ``inputs`` should hold only what was known at the cutoff.
    """
    inputs = pricing_inputs(instrument, inputs or LegInputs())
    if statuses is None:
        statuses = determine_periods(instrument, inputs, as_of=as_of, calendar=calendar)
    state = {(s.leg_id, s.period_id): s.determination_state for s in statuses}
    found = []
    for leg in instrument.legs:
        if leg.quantity_rule.monetary:
            continue
        sign = leg_sign(leg, perspective)
        for period in instrument.periods(leg.leg_id, calendar=calendar):
            if period.accrual_end < as_of and state.get((leg.leg_id, period.period_id)) in _SETTLED:
                continue
            quantity, basis = period_volume(leg, period, inputs, expected_volumes=expected_volumes)
            window = leg.price_rule.fixing_window(period.accrual_start, period.accrual_end) if leg.benchmarks \
                else (None, None)
            found.append(VolumeExposure(
                instrument_id=str(instrument.instrument_id), leg_id=str(leg.leg_id), period_id=str(period.period_id),
                perspective=PartyRole(perspective).value, leg_kind=leg.kind.value,
                commodity_id=None if leg.commodity is None else str(leg.commodity.commodity_id),
                benchmark_ids=tuple(b.benchmark_id for b in leg.benchmarks),
                quantity=None if quantity is None else sign * quantity, unit=leg.quantity_rule.unit, basis=basis,
                calculation_start=period.accrual_start, calculation_end=period.accrual_end,
                pricing_start=window[0], pricing_end=window[1], payment_date=period.payment_date))
    return tuple(found)
