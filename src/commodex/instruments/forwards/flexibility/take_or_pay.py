"""Take-or-pay: minimum purchase commitments, period reconciliation and shortfall charges.

For each period, ``shortfall = max(adjusted minimum - eligible quantity, 0)``
where:

* the adjusted minimum removes force majeure and seller non-performance
  quantities (when the contract says so);
* the eligible quantity is what was taken, plus excused quantities, plus any
  carry-forward credit from earlier excess.

Excess taken above the minimum first recovers make-up credit (quantity paid
for earlier), then may create carry-forward credit. Paid shortfall creates
make-up credit when make-up rights apply; credits expire as the contract
says. Cumulative minimums compare running totals instead.

The monetary charge is handed to the cashflow engine
(:meth:`ShortfallCharge.to_fee_spec` builds a ``TAKE_OR_PAY`` fee). A
take-or-pay payment is never treated as a physical delivery: it moves no
quantity and discharges no delivery obligation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ....core.conventions.contract import TakeOrPayRule
from ...cashflows.charges.fees import (
    ChargeCalculationBasis,
    ChargeCalculationRule,
    ChargeRateKind,
    FeeSpec,
)
from ...cashflows.enums import CashFlowComponentKind, CashFlowType, EconomicPurpose
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .carry_forward import CarryForwardRule, CreditBank
from .make_up import MakeUpTerms, recover_make_up

__all__ = [
    "PeriodTake",
    "ShortfallCharge",
    "TakeOrPayPeriodResult",
    "TakeOrPayReconciliation",
    "TakeOrPayTerms",
    "reconcile_take_or_pay",
]


def _zero_if_none(value, unit):
    return value if value is not None else QuantityAmount.zero(unit)


def _positive(amount: QuantityAmount) -> QuantityAmount:
    return amount if amount.magnitude > 0 else QuantityAmount.zero(amount.unit)


@dataclass(frozen=True, slots=True)
class PeriodTake:
    """What happened in one period: quantity taken and quantities that reduce or excuse the minimum."""

    period: str
    taken: QuantityAmount
    excused: QuantityAmount | None = None
    seller_shortfall: QuantityAmount | None = None
    force_majeure: QuantityAmount | None = None

    def __post_init__(self):
        object.__setattr__(self, "period", _text(self.period, "period"))
        for name in ("taken", "excused", "seller_shortfall", "force_majeure"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, QuantityAmount) or value.magnitude < 0):
                raise ForwardValidationError(f"{name} must be a non-negative QuantityAmount")


@dataclass(frozen=True, slots=True)
class TakeOrPayTerms:
    periods: tuple[str, ...]
    minimum: QuantityAmount | Mapping[str, QuantityAmount]
    shortfall_price: Decimal
    currency: str
    price_fraction: Decimal = Decimal(1)
    price_overrides: Mapping[str, Decimal] = field(default_factory=dict)
    cumulative: bool = False
    force_majeure_reduces_minimum: bool = True
    seller_shortfall_reduces_minimum: bool = True
    carry_forward: CarryForwardRule | None = None
    make_up: MakeUpTerms | None = None

    def __post_init__(self):
        periods = tuple(_text(p, "period") for p in self.periods)
        if not periods or len(set(periods)) != len(periods):
            raise ForwardValidationError("Take-or-pay periods must be unique and non-empty")
        object.__setattr__(self, "periods", periods)
        if isinstance(self.minimum, QuantityAmount):
            object.__setattr__(self, "minimum", dict.fromkeys(periods, self.minimum))
        else:
            object.__setattr__(self, "minimum", dict(self.minimum))
        if set(self.minimum) != set(periods):
            raise ForwardValidationError("Give a minimum for every take-or-pay period")
        if len({m.unit for m in self.minimum.values()}) != 1:
            raise ForwardValidationError("Minimums must share one unit")
        object.__setattr__(self, "shortfall_price", _exact_decimal(self.shortfall_price, "shortfall_price"))
        object.__setattr__(self, "price_fraction", _exact_decimal(self.price_fraction, "price_fraction"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_overrides", {k: _exact_decimal(v, "price") for k, v in self.price_overrides.items()})
        if self.cumulative and self.carry_forward is not None:
            raise ForwardValidationError("A cumulative minimum already credits excess; carry-forward would count it twice")

    @property
    def unit(self) -> str:
        return next(iter(self.minimum.values())).unit

    @classmethod
    def from_rule(cls, rule: TakeOrPayRule, *, periods, contract_quantity, shortfall_price, currency,
                  make_up: MakeUpTerms | None = None, **options) -> TakeOrPayTerms:
        """Minimum and price fraction from the core :class:`TakeOrPayRule`."""
        minimum = QuantityAmount(rule.minimum_take_for(contract_quantity), rule.quantity_unit)
        if rule.make_up_enabled and make_up is None:
            make_up = MakeUpTerms()
        return cls(tuple(periods), minimum, shortfall_price, currency, price_fraction=rule.shortfall_price_fraction,
                   force_majeure_reduces_minimum=rule.force_majeure_reduces_minimum, make_up=make_up, **options)

    def unit_price(self, period: str) -> Decimal:
        return self.price_overrides.get(period, self.shortfall_price) * self.price_fraction


@dataclass(frozen=True, slots=True)
class ShortfallCharge:
    """The take-or-pay amount for one period; a payment, never a delivery."""

    period: str
    quantity: QuantityAmount
    unit_price: Decimal
    currency: str

    @property
    def amount(self) -> Decimal:
        return self.quantity.magnitude * self.unit_price

    @property
    def is_physical_delivery(self) -> bool:
        return False

    def to_fee_spec(self, *, cashflow_id: str, instrument_id: str, payer, receiver, payment_date: date | None,
                    determination_date: date | None = None) -> FeeSpec:
        """A ``TAKE_OR_PAY`` fee for the cashflow engine (``build_fee_cashflow``)."""
        rule = ChargeCalculationRule(basis=ChargeCalculationBasis.TRANSACTION_QUANTITY,
                                     rate_kind=ChargeRateKind.PER_UNIT, rate=self.unit_price,
                                     basis_unit=self.quantity.unit,
                                     description=f"Take-or-pay shortfall {self.period}")
        return FeeSpec(cashflow_id=cashflow_id, instrument_id=instrument_id, currency=self.currency, payer=payer,
                       receiver=receiver, payment_date=payment_date, rule=rule, basis_value=self.quantity.magnitude,
                       determination_date=determination_date, cashflow_type=CashFlowType.TAKE_OR_PAY,
                       economic_purpose=EconomicPurpose.COMPENSATION, component_kind=CashFlowComponentKind.CAPACITY)


@dataclass(frozen=True, slots=True)
class TakeOrPayPeriodResult:
    period: str
    minimum: QuantityAmount
    adjusted_minimum: QuantityAmount
    taken: QuantityAmount
    excused: QuantityAmount
    carry_forward_used: QuantityAmount
    eligible: QuantityAmount
    shortfall: QuantityAmount
    excess: QuantityAmount
    make_up_recovered: QuantityAmount
    carry_forward_created: QuantityAmount
    make_up_created: QuantityAmount
    expired: QuantityAmount
    charge: ShortfallCharge | None


@dataclass(frozen=True, slots=True)
class TakeOrPayReconciliation:
    terms: TakeOrPayTerms
    results: tuple[TakeOrPayPeriodResult, ...]
    make_up_bank: CreditBank
    carry_forward_bank: CreditBank

    @property
    def charges(self) -> tuple[ShortfallCharge, ...]:
        return tuple(r.charge for r in self.results if r.charge is not None)

    @property
    def total_shortfall(self) -> QuantityAmount:
        total = QuantityAmount.zero(self.terms.unit)
        for result in self.results:
            total = total + result.shortfall
        return total

    def result(self, period: str) -> TakeOrPayPeriodResult:
        for result in self.results:
            if result.period == period:
                return result
        raise ForwardValidationError(f"Period {period} has not been reconciled")


def reconcile_take_or_pay(terms: TakeOrPayTerms, takes: Iterable[PeriodTake]) -> TakeOrPayReconciliation:
    """Reconcile each completed period in contract order (periods must be supplied without gaps)."""
    takes = {t.period: t for t in takes}
    unknown = set(takes) - set(terms.periods)
    if unknown:
        raise ForwardValidationError(f"Unknown take-or-pay periods: {sorted(unknown)}")
    done = [p for p in terms.periods if p in takes]
    if done != list(terms.periods[:len(done)]):
        raise ForwardValidationError("Periods must be reconciled in order without gaps")
    unit = terms.unit
    make_up = CreditBank(terms.periods, unit)
    carry = CreditBank(terms.periods, unit)
    cumulative_adjusted = cumulative_eligible = cumulative_shortfall = QuantityAmount.zero(unit)
    results = []
    for period in done:
        take = takes[period]
        minimum = terms.minimum[period]
        taken = minimum.compatible(take.taken)
        excused = _zero_if_none(take.excused, unit)
        reductions = QuantityAmount.zero(unit)
        if terms.force_majeure_reduces_minimum:
            reductions = reductions + _zero_if_none(take.force_majeure, unit)
        if terms.seller_shortfall_reduces_minimum:
            reductions = reductions + _zero_if_none(take.seller_shortfall, unit)
        adjusted = _positive(minimum - reductions)
        own = taken + excused
        carry_used = QuantityAmount.zero(unit)
        if terms.carry_forward is not None and own.exact < adjusted.exact:
            carry, carry_used = carry.use(period, adjusted - own)
        eligible = own + carry_used
        if terms.cumulative:
            cumulative_adjusted = cumulative_adjusted + adjusted
            cumulative_eligible = cumulative_eligible + eligible
            shortfall = _positive(cumulative_adjusted - cumulative_eligible - cumulative_shortfall)
            cumulative_shortfall = cumulative_shortfall + shortfall
        else:
            shortfall = _positive(adjusted - eligible)
        excess = _positive(taken - _positive(adjusted - excused))
        recovered = QuantityAmount.zero(unit)
        if terms.make_up is not None:
            make_up, recovered = recover_make_up(make_up, terms.make_up, period=period, taken=taken,
                                                 minimum=_positive(adjusted - excused))
        carry_created = QuantityAmount.zero(unit)
        if terms.carry_forward is not None:
            spare = _positive(excess - recovered)
            cap = terms.carry_forward.cap(minimum)
            carry_created = spare if spare.exact <= cap.exact else cap
            carry = carry.add(f"CF-{period}", period, carry_created, lifetime=terms.carry_forward.max_periods)
        made_up = QuantityAmount.zero(unit)
        if terms.make_up is not None and not shortfall.is_zero():
            make_up = make_up.add(f"MU-{period}", period, shortfall, lifetime=terms.make_up.lifetime)
            made_up = shortfall
        make_up, lost_make_up = make_up.expire(period)
        carry, lost_carry = carry.expire(period)
        charge = None
        if not shortfall.is_zero():
            charge = ShortfallCharge(period, shortfall, terms.unit_price(period), terms.currency)
        results.append(TakeOrPayPeriodResult(period, minimum, adjusted, taken, excused, carry_used, eligible, shortfall,
                                             excess, recovered, carry_created, made_up, lost_make_up + lost_carry,
                                             charge))
    return TakeOrPayReconciliation(terms, tuple(results), make_up, carry)
