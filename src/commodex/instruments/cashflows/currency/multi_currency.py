"""Work with cashflow sets that span several currencies without ever silently mixing them.

* :func:`currencies_of`, :func:`split_by_currency` and :func:`require_single_currency`
  inspect and guard a set.
* :func:`currency_exposure` gives the signed net per currency as a
  :class:`~..money.MoneyBasket`, so currencies stay apart.
* :func:`value_in_reporting_currency` turns that exposure into one reporting
  figure at one valuation date. Each currency's net is converted explicitly,
  and any currency whose fixing is missing is listed rather than dropped or
  valued at a guessed rate, so an incomplete total is visible as incomplete.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ..base import CashFlow
from ..enums import CashFlowStatus
from ..exceptions import CurrencyMismatchError
from ..identifiers import CurrencyCode
from ..money import Money, MoneyBasket
from ..references import PartyReference
from .conversion import ConversionDateRule, ConversionPolicy
from .fx import FXConversionResult, FXFixingRequirement, resolve_fx_conversion
from .fx_fixings import FXFixingPool

__all__ = [
    "CurrencyValuationLine",
    "ReportingValuation",
    "currencies_of",
    "currency_exposure",
    "require_single_currency",
    "split_by_currency",
    "value_in_reporting_currency",
]

_ZERO = Decimal("0")
_INACTIVE = frozenset({CashFlowStatus.CANCELLED, CashFlowStatus.SUPERSEDED, CashFlowStatus.REVERSED})


def _flows(cashflows: Iterable[CashFlow], exclude_inactive: bool) -> list[CashFlow]:
    out = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if not (exclude_inactive and cf.status in _INACTIVE):
            out.append(cf)
    return out


def currencies_of(cashflows: Iterable[CashFlow], *, exclude_inactive: bool = False) -> tuple[CurrencyCode, ...]:
    """Distinct currencies, sorted."""
    return tuple(sorted({cf.currency for cf in _flows(cashflows, exclude_inactive)}, key=str))


def split_by_currency(
    cashflows: Iterable[CashFlow],
    *,
    exclude_inactive: bool = False,
) -> Mapping[CurrencyCode, tuple[CashFlow, ...]]:
    """Cashflows per currency, keys sorted, input order kept within each."""
    out: dict[CurrencyCode, list[CashFlow]] = {}
    for cf in _flows(cashflows, exclude_inactive):
        out.setdefault(cf.currency, []).append(cf)
    return MappingProxyType({k: tuple(out[k]) for k in sorted(out, key=str)})


def require_single_currency(cashflows: Iterable[CashFlow], *, exclude_inactive: bool = False) -> CurrencyCode:
    """The one currency of the set. Raises :class:`CurrencyMismatchError` if there are several, ValueError if none."""
    ccys = currencies_of(cashflows, exclude_inactive=exclude_inactive)
    if not ccys:
        raise ValueError("No cashflows to take a currency from")
    if len(ccys) > 1:
        raise CurrencyMismatchError(f"Cashflows span several currencies: {', '.join(map(str, ccys))}")
    return ccys[0]


def _signed(cf: CashFlow, party: PartyReference | str | None) -> Decimal | None:
    if party is not None and cf.payer is not None and cf.receiver is not None:
        return cf.signed_amount_for_party(party)
    return cf.signed_amount


def currency_exposure(
    cashflows: Iterable[CashFlow],
    *,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> MoneyBasket:
    """Signed net per currency. Cashflows without an amount are left out.

    A currency whose flows net to exactly zero stays in the basket, so an
    offset position is distinguishable from no position.
    """
    items = []
    for cf in _flows(cashflows, exclude_inactive):
        signed = _signed(cf, perspective_party)
        if signed is not None:
            items.append(Money(signed, str(cf.currency)))
    return MoneyBasket.from_iterable(items)


@dataclass(frozen=True, slots=True)
class CurrencyValuationLine:
    """One currency's net and its value in the reporting currency (None while pending)."""

    currency: CurrencyCode
    local_net: Decimal
    reporting_value: Decimal | None
    conversion: FXConversionResult | None
    unresolved_count: int = 0

    @property
    def is_valued(self) -> bool:
        return self.reporting_value is not None


@dataclass(frozen=True, slots=True)
class ReportingValuation:
    """Exposure valued in one reporting currency at one date.

    ``total`` adds only valued lines. Check :attr:`is_complete` before
    treating it as the full position.
    """

    reporting_currency: CurrencyCode
    valuation_date: date
    lines: Mapping[CurrencyCode, CurrencyValuationLine]
    total: Money

    @property
    def missing_currencies(self) -> tuple[CurrencyCode, ...]:
        return tuple(c for c, line in self.lines.items() if not line.is_valued)

    @property
    def unresolved_count(self) -> int:
        return sum(line.unresolved_count for line in self.lines.values())

    @property
    def is_complete(self) -> bool:
        return not self.missing_currencies and not self.unresolved_count


def value_in_reporting_currency(
    cashflows: Iterable[CashFlow],
    policy: ConversionPolicy,
    *,
    pool: FXFixingPool | None = None,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> ReportingValuation:
    """Value every currency's net in ``policy.target_currency`` on ``policy.fixed_date``.

    The policy must use ``date_rule=FIXED``, because a valuation has one date.
    Rates come from the policy's contractual fixed rates first, then from
    ``pool``. A currency with no usable rate keeps ``reporting_value=None``.
    """
    if policy.date_rule is not ConversionDateRule.FIXED or policy.fixed_date is None:
        raise ValueError("A reporting valuation needs a policy with date_rule=FIXED and a fixed_date")
    when = policy.fixed_date
    target = policy.target_currency
    flows = _flows(cashflows, exclude_inactive)
    lines: dict[CurrencyCode, CurrencyValuationLine] = {}
    total = _ZERO
    for ccy, members in split_by_currency(flows).items():
        net = _ZERO
        unresolved = 0
        for cf in members:
            signed = _signed(cf, perspective_party)
            if signed is None:
                unresolved += 1
            else:
                net += signed
        if ccy == target:
            lines[ccy] = CurrencyValuationLine(ccy, net, net, None, unresolved)
            total += net
            continue
        req = FXFixingRequirement(
            source_currency=str(ccy),
            target_currency=target,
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
        fixed = policy.fixed_rate_for(CurrencyCode(str(ccy)), target)
        rate_set = pool.rate_set_for(req) if fixed is None and pool is not None else None
        conv = resolve_fx_conversion(
            Money(net, str(ccy)), req,
            fx_rate_set=rate_set, fixed_rate=fixed, rounding_schedule=policy.rounding_schedule,
        )
        value = conv.rounded_converted_amount if conv.resolved else None
        if value is not None:
            total += value
        lines[ccy] = CurrencyValuationLine(ccy, net, value, conv, unresolved)
    return ReportingValuation(target, when, MappingProxyType(lines), Money(total, str(target)))
