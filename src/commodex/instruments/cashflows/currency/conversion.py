"""Convert many cashflows into one target currency under one contractual FX policy.

:func:`~.fx.convert_cashflow_currency` converts one cashflow with the rate you
give it. :func:`convert_cashflows` handles the portfolio case: it works out
each cashflow's conversion date from a :class:`ConversionPolicy`, builds the
:class:`~.fx.FXFixingRequirement`, finds the fixing in an
:class:`~.fx_fixings.FXFixingPool` (or uses a contractually fixed rate), and
converts. Cashflows whose fixing has not been published come back unresolved,
with the missing fixing named in ``outstanding_inputs``. They are never
converted at a substitute rate.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

from ..base import CashFlow
from ..exceptions import InvalidFXConversionError
from ..identifiers import CashFlowId, CurrencyCode
from ..money import resolve_currency_unit
from .fx import (
    CashFlowFXConversionOutcome,
    ContractualFixedFXRate,
    FXFixingRequirement,
    convert_cashflow_currency,
)
from .fx_fixings import FXFixingPool
from .roles import CurrencyRole
from .rounding import RoundingSchedule

__all__ = [
    "ConversionBatch",
    "ConversionDateRule",
    "ConversionPolicy",
    "conversion_date_for",
    "convert_cashflows",
    "fx_requirement_for",
    "requirements_for",
]


class ConversionDateRule(StrEnum):
    """Which cashflow date the FX fixing is taken on (before any offset)."""

    PAYMENT_DATE = "payment_date"
    DETERMINATION_DATE = "determination_date"
    ACCRUAL_END = "accrual_end"
    FIXED = "fixed"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversionPolicy:
    """Contractual FX terms shared by a batch of conversions.

    ``offset_days`` shifts the chosen date in calendar days (e.g. ``-2`` for a
    fixing two days before payment). Business-day offsets belong to the caller,
    who can pass ``date_rule=FIXED`` with an adjusted ``fixed_date``.
    """

    target_currency: CurrencyCode
    date_rule: ConversionDateRule = ConversionDateRule.PAYMENT_DATE
    fixed_date: date | None = None
    offset_days: int = 0
    source_role: CurrencyRole = CurrencyRole.CONTRACT
    target_role: CurrencyRole = CurrencyRole.SETTLEMENT
    required_source: str | None = None
    required_tenor: str | None = None
    required_methodology: str | None = None
    allow_inverse: bool = True
    allow_triangulation: bool = False
    triangulation_pivot: CurrencyCode | None = None
    fixed_rates: tuple[ContractualFixedFXRate, ...] = ()
    rounding_schedule: RoundingSchedule | None = None

    def __post_init__(self) -> None:
        target = resolve_currency_unit(self.target_currency)
        if target.is_fractional:
            raise InvalidFXConversionError("ConversionPolicy.target_currency must be a major ISO currency")
        object.__setattr__(self, "target_currency", target.major_currency)
        object.__setattr__(self, "date_rule", ConversionDateRule(self.date_rule))
        object.__setattr__(self, "source_role", CurrencyRole(self.source_role))
        object.__setattr__(self, "target_role", CurrencyRole(self.target_role))
        if (self.date_rule is ConversionDateRule.FIXED) != (self.fixed_date is not None):
            raise ValueError("fixed_date is required with date_rule=FIXED and only then")
        if type(self.offset_days) is not int:
            raise TypeError("offset_days must be an int")
        object.__setattr__(self, "fixed_rates", tuple(self.fixed_rates))
        for rate in self.fixed_rates:
            if not isinstance(rate, ContractualFixedFXRate):
                raise TypeError(f"Expected ContractualFixedFXRate, got {type(rate).__name__}")

    def fixed_rate_for(self, source: CurrencyCode, target: CurrencyCode) -> ContractualFixedFXRate | None:
        """The contractual rate covering ``source -> target`` (or its inverse, if allowed)."""
        for rate in self.fixed_rates:
            if (rate.base_currency, rate.quote_currency) == (source, target):
                return rate
        if self.allow_inverse:
            for rate in self.fixed_rates:
                if (rate.base_currency, rate.quote_currency) == (target, source):
                    return rate
        return None


def conversion_date_for(cashflow: CashFlow, policy: ConversionPolicy) -> date | None:
    """The FX fixing date for ``cashflow`` under ``policy``, or None if its source date is missing."""
    rule = policy.date_rule
    if rule is ConversionDateRule.FIXED:
        base = policy.fixed_date
    elif rule is ConversionDateRule.PAYMENT_DATE:
        base = cashflow.effective_payment_date
    elif rule is ConversionDateRule.DETERMINATION_DATE:
        base = cashflow.determination_date
    else:
        base = cashflow.accrual_end
    return base + timedelta(days=policy.offset_days) if base is not None else None


def fx_requirement_for(cashflow: CashFlow, policy: ConversionPolicy) -> FXFixingRequirement | None:
    """The fixing requirement for one cashflow, or None when no conversion date can be set."""
    when = conversion_date_for(cashflow, policy)
    if when is None:
        return None
    return FXFixingRequirement(
        source_currency=str(cashflow.currency),
        target_currency=policy.target_currency,
        conversion_date=when,
        source_role=policy.source_role,
        target_role=policy.target_role,
        required_source=policy.required_source,
        required_tenor=policy.required_tenor,
        required_methodology=policy.required_methodology,
        triangulation_pivot=policy.triangulation_pivot,
        allow_inverse=policy.allow_inverse,
        allow_triangulation=policy.allow_triangulation,
    )


@dataclass(frozen=True, slots=True)
class ConversionBatch:
    """Outcome of converting a batch, in input order.

    ``unchanged`` holds cashflows already in the target currency, and
    ``undated`` those with no date to fix on. Both are passed through as they are.
    """

    target_currency: CurrencyCode
    outcomes: tuple[CashFlowFXConversionOutcome, ...] = ()
    unchanged: tuple[CashFlow, ...] = ()
    undated: tuple[CashFlow, ...] = ()
    _order: tuple[CashFlow, ...] = field(default=(), repr=False)

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        """Every cashflow after conversion, in input order (undated ones unconverted)."""
        return self._order

    @property
    def converted(self) -> tuple[CashFlow, ...]:
        return tuple(o.cashflow for o in self.outcomes if o.conversion.resolved)

    @property
    def pending(self) -> tuple[CashFlow, ...]:
        """Converted cashflows still waiting for their FX fixing (or their own amount)."""
        return tuple(o.cashflow for o in self.outcomes if not o.conversion.resolved)

    @property
    def is_complete(self) -> bool:
        return not self.pending and not self.undated


def convert_cashflows(
    cashflows: Iterable[CashFlow],
    policy: ConversionPolicy,
    *,
    pool: FXFixingPool | None = None,
    id_suffix: str | None = None,
) -> ConversionBatch:
    """Convert every cashflow not already in ``policy.target_currency``.

    For each one, a contractual fixed rate covering the pair is used first;
    otherwise the fixing comes from ``pool``. With no pool, or no matching
    fixing, the cashflow is returned unresolved and pending. ``id_suffix``
    gives converted cashflows new ids (``"<id><suffix>"``); by default they keep theirs.
    Ambiguous fixings (several qualifying sources) raise rather than pick one.
    """
    if not isinstance(policy, ConversionPolicy):
        raise TypeError(f"Expected ConversionPolicy, got {type(policy).__name__}")
    if pool is not None and not isinstance(pool, FXFixingPool):
        raise TypeError(f"Expected FXFixingPool, got {type(pool).__name__}")
    target = policy.target_currency
    outcomes: list[CashFlowFXConversionOutcome] = []
    unchanged: list[CashFlow] = []
    undated: list[CashFlow] = []
    order: list[CashFlow] = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if cf.currency == target:
            unchanged.append(cf)
            order.append(cf)
            continue
        req = fx_requirement_for(cf, policy)
        if req is None:
            undated.append(cf)
            order.append(cf)
            continue
        fixed = policy.fixed_rate_for(req.source_major_currency, target)
        rate_set = None
        if fixed is None and pool is not None:
            rate_set = pool.rate_set_for(req)
        new_id = CashFlowId(f"{cf.cashflow_id}{id_suffix}") if id_suffix else None
        outcome = convert_cashflow_currency(
            cf, req,
            new_cashflow_id=new_id,
            fx_rate_set=rate_set,
            fixed_rate=fixed,
            rounding_schedule=policy.rounding_schedule,
        )
        outcomes.append(outcome)
        order.append(outcome.cashflow)
    return ConversionBatch(target, tuple(outcomes), tuple(unchanged), tuple(undated), tuple(order))


def requirements_for(cashflows: Sequence[CashFlow], policy: ConversionPolicy) -> tuple[FXFixingRequirement, ...]:
    """Fixing requirements for every dated cashflow not already in the target currency."""
    out = []
    for cf in cashflows:
        if cf.currency == policy.target_currency:
            continue
        req = fx_requirement_for(cf, policy)
        if req is not None:
            out.append(req)
    return tuple(out)

