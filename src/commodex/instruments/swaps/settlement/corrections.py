"""Corrections: a benchmark revised after a period was settled.

    dC_i = Q_i x (S_revised_i - S_original_i)

Changing one day of a 20-day average by $1.00 changes the average by $0.05,
so a 10,000 barrel payment changes by $500.

The rules follow the futures settlement corrections:

* a correction names the period it corrects, and an unknown period is refused;
* it states the price it corrects, which must be the price actually settled;
* it applies only within the contract's correction window
  (``SwapSettlementTerms.correction_window_days``, counted in calendar days
  from the payment date); outside it, the result records why nothing applies;
* the original record is kept. :func:`supersede_cashflows` hands the revision
  to :func:`~commodex.instruments.cashflows.generation.incremental.reconcile_incremental_generation`,
  which adds a linked adjustment and never rewrites the paid cash flow.

Swap periods do not chain from one price to the next, so unlike a futures
settlement chain no following period needs adjusting.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ...cashflows.generation.incremental import reconcile_incremental_generation
from ...cashflows.generation.inputs import RevisedObservationInput
from ..enums import AmountStatus
from ..exceptions import InvalidSwapCorrectionError
from ..identifiers import LegId, PeriodId
from ..legs.base import LegInputs, LegPeriodAmount, evaluate_period
from ..pricing.common_pricing import pricing_inputs
from ..pricing.conversion import price_unit_factor

__all__ = ["CorrectionResult", "PeriodCorrection", "correct_period", "supersede_cashflows"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodCorrection:
    """A revision to one settled period.

    Give the revised fixings (``benchmark -> {date: value}``, merged over the
    original inputs and re-evaluated) or, for a single-price period, the
    ``revised_price`` directly.
    """

    correction_id: str
    leg_id: LegId
    period_id: PeriodId
    prior_price: Decimal
    revised_on: date
    revised_fixings: Mapping[str, Mapping[date, Decimal]] = field(default_factory=dict)
    revised_price: Decimal | None = None
    reason: str = "benchmark revision"

    def __post_init__(self):
        if not isinstance(self.correction_id, str) or not self.correction_id.strip():
            raise InvalidSwapCorrectionError("A correction has an id")
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        object.__setattr__(self, "period_id", PeriodId(self.period_id))
        for name in ("prior_price", "revised_price"):
            value = getattr(self, name)
            if value is None:
                continue
            if isinstance(value, (bool, float)):
                raise InvalidSwapCorrectionError(f"{name} must be exact")
            object.__setattr__(self, name, Decimal(str(value)))
        if type(self.revised_on) is not date:
            raise InvalidSwapCorrectionError("revised_on must be a date")
        fixings = {str(b): MappingProxyType(dict(v)) for b, v in (self.revised_fixings or {}).items()}
        object.__setattr__(self, "revised_fixings", MappingProxyType(fixings))
        if bool(fixings) == (self.revised_price is not None):
            raise InvalidSwapCorrectionError("A correction gives revised fixings or a revised price, not both")


@dataclass(frozen=True, slots=True, kw_only=True)
class CorrectionResult:
    """What a correction changes: the signed difference, linked to the original period record."""

    correction: PeriodCorrection
    original: LegPeriodAmount
    revised_price: Decimal | None
    revised_amount: Decimal | None  # the period amount after the correction (signed like the leg)
    delta: Decimal  # revised minus original, in the leg's payment currency; zero when not applied
    applied: bool
    reason: str = ""

    @property
    def leg_id(self) -> LegId:
        return self.correction.leg_id

    @property
    def period_id(self) -> PeriodId:
        return self.correction.period_id

    @property
    def correction_id(self) -> str:
        return self.correction.correction_id

    @property
    def currency(self) -> str:
        return str(self.original.currency)


def correct_period(instrument, correction: PeriodCorrection, *, settled: LegPeriodAmount, inputs: LegInputs,
                   calendar=None) -> CorrectionResult:
    """Apply ``correction`` to the ``settled`` record of its period.

    ``inputs`` are the inputs the period was settled on; revised fixings are
    laid over them and the period is re-evaluated, so every rounding and
    conversion of the original applies again.
    """
    leg_ids = {leg.leg_id for leg in instrument.legs}
    if correction.leg_id not in leg_ids:
        raise InvalidSwapCorrectionError(f"Correction {correction.correction_id} names leg {correction.leg_id}, "
                                         f"which swap {instrument.instrument_id} does not have")
    leg = instrument.leg(correction.leg_id)
    period = next((p for p in instrument.periods(leg.leg_id, calendar=calendar)
                   if p.period_id == correction.period_id), None)
    if period is None:
        raise InvalidSwapCorrectionError(f"Correction {correction.correction_id} names period {correction.period_id}, "
                                         f"which leg {leg.leg_id} does not have")
    if (settled.leg_id, settled.period_id) != (correction.leg_id, correction.period_id):
        raise InvalidSwapCorrectionError("The settled record is for another period")
    if settled.status is not AmountStatus.RESOLVED:
        raise InvalidSwapCorrectionError(f"Period {period.period_id} was never determined; there is nothing to "
                                         "correct, evaluate it with the revised fixings instead")
    if not leg.price_rule.observed:
        raise InvalidSwapCorrectionError(f"Leg {leg.leg_id} has a fixed price; a benchmark revision does not change it")
    if settled.price != correction.prior_price:
        raise InvalidSwapCorrectionError(
            f"Correction {correction.correction_id} corrects a price of {correction.prior_price}, but period "
            f"{period.period_id} settled at {settled.price}")
    window = instrument.settlement_terms.correction_window_days
    if window is None or (correction.revised_on - settled.payment_date).days > window:
        why = ("the contract has no correction window" if window is None
               else f"revised {correction.revised_on}, more than {window} days after payment on "
                    f"{settled.payment_date}")
        return CorrectionResult(correction=correction, original=settled, revised_price=None, revised_amount=None,
                                delta=Decimal(0), applied=False, reason=f"Not applied: {why}")
    if correction.revised_price is not None:
        factor = price_unit_factor(leg)
        change = (correction.revised_price - settled.price) * settled.quantity
        change = factor.apply(change) if factor is not None else change
        if settled.fx_rate is not None:
            change *= settled.fx_rate
        revised_amount = leg.rounding.round_amount(settled.unrounded_amount + change, str(settled.currency))
        revised_price = correction.revised_price
    else:
        merged = {b: dict(v) for b, v in inputs.fixings.items()}
        for benchmark, values in correction.revised_fixings.items():
            merged.setdefault(benchmark, {}).update(values)
        revised_inputs = pricing_inputs(instrument, replace(inputs, fixings=merged))
        fx = (instrument.settlement_terms.fx_for(leg.price_rule.price_currency, leg.payment_currency)
              if leg.converted else None)
        revised = evaluate_period(leg, period, revised_inputs, fx=fx)
        if revised.status is not AmountStatus.RESOLVED:
            raise InvalidSwapCorrectionError(f"Period {period.period_id} is not fully determined on the revised "
                                             f"inputs: {', '.join(revised.missing)}")
        revised_amount, revised_price = revised.amount, revised.price
    return CorrectionResult(correction=correction, original=settled, revised_price=revised_price,
                            revised_amount=revised_amount, delta=revised_amount - settled.amount, applied=True,
                            reason=correction.reason)


def supersede_cashflows(prior_cashflows: Sequence, results: Sequence[CorrectionResult], *,
                        cashflow_ids: Mapping[tuple[str, str], str], payment_dates: Mapping[str, date] | None = None):
    """Hand applied corrections to the cash flow engine's incremental reconciliation.

    ``cashflow_ids`` maps ``(leg_id, period_id)`` to the id of the settled
    cash flow. Each applied correction becomes a revised observation, so the
    engine keeps the paid record and adds a linked adjustment for the
    difference. Returns the engine's ``(cashflows, diff)``.
    """
    prior = tuple(prior_cashflows)
    by_id = {str(cf.cashflow_id): cf for cf in prior}
    revisions = []
    for result in results:
        if not result.applied or result.delta == 0:
            continue
        key = (str(result.leg_id), str(result.period_id))
        if key not in cashflow_ids or cashflow_ids[key] not in by_id:
            raise InvalidSwapCorrectionError(f"No settled cash flow is given for {key[0]}/{key[1]}")
        target = by_id[cashflow_ids[key]]
        # the settled cash flow's amount is a magnitude from its actual payer; follow the leg amount's sign
        same_way = result.original.amount >= 0
        revised = target.amount.value + (result.delta if same_way else -result.delta)
        revisions.append(RevisedObservationInput(
            revision_key=f"{result.correction_id}",
            prior_cashflow_id=target.cashflow_id, revised_amount=revised, currency=target.currency,
            payment_date=(payment_dates or {}).get(result.correction_id), revision_reason=result.reason,
            observation_reference=f"correction:{result.correction_id}:{result.leg_id}/{result.period_id}",
            attributes={"correction_id": result.correction_id, "period_id": str(result.period_id),
                        "prior_price": str(result.correction.prior_price),
                        "revised_price": str(result.revised_price)}))
    return reconcile_incremental_generation(prior, prior, revised_observations=tuple(revisions))
