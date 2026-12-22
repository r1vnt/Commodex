"""Per-currency totals over cashflows. Different currencies are never summed together.

Signs follow :attr:`CashFlow.signed_amount`: positive is received, negative
is paid. Pass ``perspective_party`` to re-sign flows that carry both payer and
receiver relative to that party instead. Cashflows with no amount yet are
counted but never contribute a value, so a total is never silently
understated without the count showing it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ..base import CashFlow
from ..enums import AmountCertainty
from ..exceptions import CurrencyMismatchError, UnresolvedCashFlowError
from ..identifiers import CurrencyCode
from ..money import Money
from ..references import PartyReference
from .aggregator import _INACTIVE_STATUSES, CurrencyAggregateTotals, _rollup_by_currency
from .enums import AggregationDimension
from .grouping import group_cashflows

__all__ = [
    "GrossTotals",
    "currency_totals",
    "gross_totals",
    "net_total",
    "totals_by",
    "totals_by_certainty",
]

_ZERO = Decimal("0")


def _active(cashflows: Iterable[CashFlow], exclude_inactive: bool) -> list[CashFlow]:
    out = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if not (exclude_inactive and cf.status in _INACTIVE_STATUSES):
            out.append(cf)
    return out


def _signed(cf: CashFlow, party: PartyReference | str | None) -> Decimal | None:
    if party is not None and cf.payer is not None and cf.receiver is not None:
        return cf.signed_amount_for_party(party)
    return cf.signed_amount


def currency_totals(
    cashflows: Iterable[CashFlow],
    *,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> Mapping[CurrencyCode, CurrencyAggregateTotals]:
    """Inflows, outflows, net, determined and projected net, one entry per currency.

    The same roll-up used by :func:`~.aggregator.aggregate_cashflows`, without
    the grouping. Cancelled, superseded and reversed flows are skipped by default.
    """
    return MappingProxyType(_rollup_by_currency(
        _active(cashflows, exclude_inactive), perspective_party=perspective_party,
    ))


def totals_by(
    cashflows: Iterable[CashFlow],
    *dimensions: AggregationDimension | str,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> Mapping[tuple[str, ...], Mapping[CurrencyCode, CurrencyAggregateTotals]]:
    """Currency totals within each group of the given dimensions."""
    groups = group_cashflows(
        cashflows, *dimensions, perspective_party=perspective_party, exclude_inactive=exclude_inactive,
    )
    return MappingProxyType({
        key: currency_totals(members, perspective_party=perspective_party, exclude_inactive=False)
        for key, members in groups.items()
    })


def totals_by_certainty(
    cashflows: Iterable[CashFlow],
    *,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> Mapping[CurrencyCode, Mapping[AmountCertainty, Decimal]]:
    """Signed net per currency, split by amount certainty (known, estimated, projected...).

    Certainties with no value yet, such as unresolved or formula amounts, appear
    only when a cashflow of that certainty carries a value.
    """
    out: dict[CurrencyCode, dict[AmountCertainty, Decimal]] = {}
    for cf in _active(cashflows, exclude_inactive):
        signed = _signed(cf, perspective_party)
        if signed is None:
            continue
        bucket = out.setdefault(cf.currency, {})
        bucket[cf.amount.certainty] = bucket.get(cf.amount.certainty, _ZERO) + signed
    return MappingProxyType({
        ccy: MappingProxyType({c: v[c] for c in sorted(v, key=lambda c: c.value)})
        for ccy, v in sorted(out.items(), key=lambda kv: str(kv[0]))
    })


@dataclass(frozen=True, slots=True)
class GrossTotals:
    """Gross receipts and payments in one currency, before any netting."""

    currency: CurrencyCode
    receipts: Decimal
    payments: Decimal
    receipt_count: int
    payment_count: int
    unresolved_count: int

    @property
    def net(self) -> Decimal:
        return self.receipts - self.payments

    @property
    def gross(self) -> Decimal:
        return self.receipts + self.payments


def gross_totals(
    cashflows: Iterable[CashFlow],
    *,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> Mapping[CurrencyCode, GrossTotals]:
    """Gross receipts and payments per currency, with counts on each side."""
    acc: dict[CurrencyCode, list] = {}
    for cf in _active(cashflows, exclude_inactive):
        row = acc.setdefault(cf.currency, [_ZERO, _ZERO, 0, 0, 0])
        signed = _signed(cf, perspective_party)
        if signed is None:
            row[4] += 1
        elif signed > 0:
            row[0] += signed
            row[2] += 1
        elif signed < 0:
            row[1] -= signed
            row[3] += 1
    return MappingProxyType({
        ccy: GrossTotals(ccy, *row) for ccy, row in sorted(acc.items(), key=lambda kv: str(kv[0]))
    })


def net_total(
    cashflows: Iterable[CashFlow],
    *,
    currency: CurrencyCode | str | None = None,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
    strict: bool = False,
) -> Money:
    """Signed net of single-currency cashflows as :class:`Money`.

    Raises :class:`CurrencyMismatchError` when the flows span currencies, or
    differ from ``currency`` if given. Unresolved amounts are skipped unless
    ``strict``, which raises :class:`UnresolvedCashFlowError` instead. An empty
    input needs ``currency`` to know what zero to return.
    """
    flows = _active(cashflows, exclude_inactive)
    target = CurrencyCode(str(currency)) if currency is not None else None
    currencies = {cf.currency for cf in flows}
    if target is not None:
        currencies.add(target)
    if len(currencies) > 1:
        raise CurrencyMismatchError(
            f"net_total needs a single currency, got {', '.join(sorted(map(str, currencies)))}",
        )
    if not currencies:
        raise ValueError("net_total of no cashflows needs an explicit currency")
    total = _ZERO
    for cf in flows:
        signed = _signed(cf, perspective_party)
        if signed is None:
            if strict:
                raise UnresolvedCashFlowError(
                    f"Cashflow {cf.cashflow_id!s} has no amount yet", cashflow_id=cf.cashflow_id,
                )
            continue
        total += signed
    return Money(total, str(currencies.pop()))
