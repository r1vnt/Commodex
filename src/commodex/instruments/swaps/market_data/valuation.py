"""Valuation inputs for a later pricing engine: quantities, fixings, forwards, pinned contracts and dates.

For each leg period the engine receives the quantity and its basis, the
contract fixed price ``K_i`` faced by the period, the payment date, the
fixings already known and the fixing days still open (with the pinned
futures contract where there is one), the supplied forward prices for those
days, and the supplied discount factor to the payment date.

``expected_average`` combines the known fixings with the supplied forward
prices for the open days, using the period's supplied daily weights or equal
weights. For a leg on several benchmarks each benchmark is averaged on its
own days and combined with the leg's weights, before the leg's multiplier
and differential, exactly as the leg engine does. It is an arithmetic
combination of supplied values, not a model, and stays None while any open
day has no usable forward price.

A forward point on a pinned futures contract must come from a futures-price
curve, or a forward curve with a stated convexity adjustment; otherwise it
is not used unless ``allow_forward_curve_for_futures`` is set.

Discount factors are matched on currency and exact payment date. For other
dates pass a ``discount_curve`` with ``discount_factor(currency, payment_date,
*, known_at)``: interpolation is the curve owner's choice, not made here. Commodex never
discounts, values the swap or solves for the zero-value fixed price.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...base.curves import CurveDeclaration, CurveKind
from ..enums import LegKind
from ..exceptions import SwapValidationError
from ..exposure.volume import QuantityBasis
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs
from .requirements import FormulaSuitability, formula_suitability, remaining_fixings

__all__ = ["DiscountFactor", "ForwardPoint", "PeriodValuationInput", "SwapValuationInputs", "valuation_inputs"]


def _exact(value, name):
    if isinstance(value, (bool, float)):
        raise SwapValidationError(f"{name} is exact; pass a Decimal, int or string")
    return Decimal(str(value))


def _times(record, *names):
    for name in names:
        value = getattr(record, name)
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise SwapValidationError(f"{name} must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPoint:
    """A supplied curve value for one fixing day of one subject (a benchmark or a pinned contract)."""

    curve: CurveDeclaration
    subject_id: str
    on: date
    value: Decimal
    as_of: datetime
    received_at: datetime

    def __post_init__(self):
        if not isinstance(self.curve, CurveDeclaration):
            raise SwapValidationError("A forward point belongs to a declared curve")
        object.__setattr__(self, "value", _exact(self.value, "value"))
        _times(self, "as_of", "received_at")


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscountFactor:
    """A supplied discount factor to one payment date in one currency."""

    curve_id: str
    currency: str
    payment_date: date
    value: Decimal
    as_of: datetime
    received_at: datetime

    def __post_init__(self):
        object.__setattr__(self, "value", _exact(self.value, "value"))
        if not self.value > 0:
            raise SwapValidationError("A discount factor is positive")
        _times(self, "as_of", "received_at")


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodValuationInput:
    leg_id: str
    period_id: str
    kind: str  # the leg kind
    payment_date: date
    quantity: Decimal | None
    quantity_basis: QuantityBasis
    fixed_price: Decimal | None  # K_i: the fixed price this period faces (fixed legs: their own price)
    determined: bool
    period_price: Decimal | None  # the final period price once determined
    known_fixings: tuple[tuple[date, Decimal], ...] = ()
    open_days: tuple[tuple[date, str], ...] = ()  # (fixing day, benchmark or pinned contract)
    forwards: tuple[ForwardPoint, ...] = ()
    expected_average: Decimal | None = None
    weight_basis: str = "equal"  # "equal", "supplied", or "mixed" across a leg's benchmarks
    discount_factor: DiscountFactor | None = None
    curve_kinds: frozenset[CurveKind] = frozenset()
    missing: tuple[str, ...] = ()  # what a pricing engine still lacks for this period


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapValuationInputs:
    instrument_id: str
    as_of: datetime
    known_at: datetime
    periods: tuple[PeriodValuationInput, ...]
    suitability: FormulaSuitability
    diagnostics: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """Every period has a price (final or expected) and a discount factor, or is already paid."""
        return all(not p.missing for p in self.periods)


def _fixed_prices(resolved, instrument) -> dict[tuple[date, date], Decimal]:
    out = {}
    for p in resolved.periods:
        if instrument.leg(p.leg_id).kind is LegKind.FIXED and p.amount is not None and p.amount.price is not None:
            out.setdefault((p.accrual_start, p.accrual_end), p.amount.price)
    return out


def valuation_inputs(swap, context, inputs: SwapResolutionInputs | None = None, *,
                     forward_points: Iterable[ForwardPoint] = (),
                     discount_factors: Iterable[DiscountFactor] = (), discount_curve=None,
                     allow_forward_curve_for_futures: bool = False) -> SwapValuationInputs:
    """Everything a pricing engine needs for each leg period at the cutoff, as supplied and resolved."""
    engine = SwapResolutionEngine()
    state = engine.run(swap, context, inputs)
    resolved = engine.finish(state)
    instrument = state.terms.instrument
    known_at = context.cutoff
    day = context.effective_at.date()
    diagnostics: list[str] = []
    points: dict[tuple[str, date], ForwardPoint] = {}
    for point in forward_points:
        if point.received_at > known_at:
            diagnostics.append(f"forward point {point.subject_id} {point.on} was received after the cutoff")
            continue
        current = points.get((point.subject_id, point.on))
        if current is None or point.received_at > current.received_at:
            points[(point.subject_id, point.on)] = point
    discounts: dict[tuple[str, date], DiscountFactor] = {}
    for factor in discount_factors:
        if factor.received_at > known_at:
            diagnostics.append(f"discount factor to {factor.payment_date} was received after the cutoff")
            continue
        discounts[(str(factor.currency), factor.payment_date)] = factor
    fixed_prices = _fixed_prices(resolved, instrument)
    market = state.pricing.inputs
    periods = []
    for p in resolved.periods:
        leg = instrument.leg(p.leg_id)
        unpaid = p.payment_date > day and (p.gross_amount is None or p.paid < p.gross_amount)
        missing: list[str] = []
        discount = None
        if unpaid:
            discount = discounts.get((str(leg.payment_currency), p.payment_date))
            if discount is None and discount_curve is not None:
                discount = discount_curve.discount_factor(str(leg.payment_currency), p.payment_date,
                                                          known_at=known_at)
                if discount is not None and (not isinstance(discount, DiscountFactor)
                                             or discount.received_at > known_at):
                    raise SwapValidationError("The discount curve must return a DiscountFactor received by the "
                                              "cutoff, or None")
        if unpaid and discount is None:
            missing.append(f"discount factor to {p.payment_date}")
        fixed = fixed_prices.get((p.accrual_start, p.accrual_end))
        known: list[tuple[date, Decimal]] = []
        open_days: list[tuple[date, str]] = []
        forwards: list[ForwardPoint] = []
        expected, basis = None, "equal"
        if leg.kind is LegKind.FIXED:
            expected = p.amount.price if p.amount is not None else None
        elif p.resolved:
            expected = p.average
        elif leg.kind is LegKind.FLOATING:
            remaining_by = remaining_fixings(state, p)
            weights_of = leg.price_rule.weights or (Decimal(1),) * len(leg.benchmarks)
            combined, bases = Decimal(0), set()
            for weight, benchmark in zip(weights_of, leg.benchmarks, strict=True):
                benchmark_id = benchmark.benchmark_id
                series = market.fixings.get(benchmark_id, {})
                remaining = remaining_by.get(benchmark_id, ())
                open_set = {d for d, _ in remaining}
                own_known = []
                for window in state.schedules.windows.get((p.leg_id, p.period_id), ()):
                    if window.benchmark_id != benchmark_id:
                        continue
                    days, _ = market.fixing_days(benchmark_id, window.start, window.end)
                    own_known += [(d, series[d]) for d in days if d not in open_set and d in series]
                known += own_known
                open_days += list(remaining)
                values = dict(own_known)
                gap = False
                for d, subject in remaining:
                    point = points.get((subject, d))
                    if point is not None and subject != benchmark_id and not point.curve.futures_equivalent \
                            and not allow_forward_curve_for_futures:
                        diagnostics.append(f"{subject} is a futures contract but curve {point.curve.curve_id} holds "
                                           "forward prices with no convexity adjustment; the point is not used")
                        point = None
                    if point is None:
                        missing.append(f"forward price for {subject} on {d}")
                        gap = True
                    else:
                        forwards.append(point)
                        values[d] = point.value
                day_weights = market.weights.get(benchmark_id, {})
                if gap or not values:
                    combined = None
                elif combined is not None:
                    if day_weights and all(d in day_weights for d in values):
                        bases.add("supplied")
                        total = sum(day_weights[d] for d in values)
                        average = sum(day_weights[d] * v for d, v in values.items()) / total
                    else:
                        bases.add("equal")
                        average = sum(values.values()) / len(values)
                    combined += weight * average
            expected = combined
            basis = "supplied" if bases == {"supplied"} else ("mixed" if len(bases) > 1 else "equal")
            kinds = {f.curve.kind for f in forwards}
            if len(kinds) > 1:
                diagnostics.append(f"{p.leg_id} {p.period_id} mixes forward-price and futures-price curves")
        else:
            missing.append(f"{leg.kind.value} leg: no expected price is formed here")
        periods.append(PeriodValuationInput(
            leg_id=p.leg_id, period_id=p.period_id, kind=leg.kind.value, payment_date=p.payment_date,
            quantity=p.quantity, quantity_basis=p.quantity_basis, fixed_price=fixed, determined=p.resolved,
            period_price=p.average if p.resolved else None, known_fixings=tuple(sorted(known)),
            open_days=tuple(open_days), forwards=tuple(forwards), expected_average=expected, weight_basis=basis,
            discount_factor=discount, curve_kinds=frozenset(f.curve.kind for f in forwards),
            missing=tuple(missing) if unpaid else ()))
    return SwapValuationInputs(instrument_id=str(instrument.instrument_id), as_of=context.effective_at,
                               known_at=known_at, periods=tuple(periods),
                               suitability=formula_suitability(swap), diagnostics=tuple(dict.fromkeys(diagnostics)))
