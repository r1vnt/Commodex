"""Decide which currency each cashflow settles in, and convert it there.

The decision follows a fixed order of precedence:

1. an explicit per-cashflow override (e.g. a currency election notice);
2. the profile's settlement currency (:class:`~.roles.MultiCurrencyProfile`);
3. the cashflow's own currency, when it is an eligible payment currency, or
   when the profile restricts nothing.

Overrides must be eligible when the profile lists eligible currencies. A
cashflow whose currency is ineligible, with no settlement currency to fall back
on, is an error, because there is no contractual basis for choosing one.

:func:`convert_to_settlement_currency` then applies the decisions through
:func:`~.conversion.convert_cashflows`, one target currency at a time,
using the same contractual FX terms for each.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType

from ..base import CashFlow
from ..exceptions import CashFlowValidationError
from ..identifiers import CashFlowId, CurrencyCode
from .conversion import ConversionBatch, ConversionPolicy, convert_cashflows
from .fx_fixings import FXFixingPool
from .roles import CurrencyRole, MultiCurrencyProfile

__all__ = [
    "SettlementCurrencyDecision",
    "SettlementCurrencyResult",
    "SettlementCurrencySource",
    "convert_to_settlement_currency",
    "resolve_settlement_currency",
]


class SettlementCurrencySource(StrEnum):
    OVERRIDE = "override"
    PROFILE = "profile"
    CASHFLOW = "cashflow"


@dataclass(frozen=True, slots=True)
class SettlementCurrencyDecision:
    cashflow_id: CashFlowId
    original_currency: CurrencyCode
    settlement_currency: CurrencyCode
    source: SettlementCurrencySource

    @property
    def requires_conversion(self) -> bool:
        return self.original_currency != self.settlement_currency


def resolve_settlement_currency(
    cashflow: CashFlow,
    profile: MultiCurrencyProfile | None = None,
    *,
    override: CurrencyCode | str | None = None,
) -> SettlementCurrencyDecision:
    """The settlement currency for one cashflow, and why it was chosen."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    if profile is not None and not isinstance(profile, MultiCurrencyProfile):
        raise TypeError(f"Expected MultiCurrencyProfile, got {type(profile).__name__}")
    eligible = profile.eligible_payment_currencies if profile is not None else ()
    own = cashflow.currency

    if override is not None:
        chosen = CurrencyCode(str(override))
        if eligible and chosen not in eligible:
            raise CashFlowValidationError(
                f"Override currency {chosen} is not an eligible payment currency "
                f"({', '.join(map(str, eligible))})",
                cashflow_id=cashflow.cashflow_id, field="settlement_currency",
            )
        source = SettlementCurrencySource.OVERRIDE
    elif profile is not None and profile.settlement_currency is not None:
        chosen, source = profile.settlement_currency, SettlementCurrencySource.PROFILE
    elif eligible and own not in eligible:
        raise CashFlowValidationError(
            f"Cashflow currency {own} is not eligible for payment and the profile names no settlement currency",
            cashflow_id=cashflow.cashflow_id, field="settlement_currency",
        )
    else:
        chosen, source = own, SettlementCurrencySource.CASHFLOW
    return SettlementCurrencyDecision(cashflow.cashflow_id, own, chosen, source)


@dataclass(frozen=True, slots=True)
class SettlementCurrencyResult:
    """Decisions and converted cashflows, both in input order, plus one batch per target currency."""

    decisions: tuple[SettlementCurrencyDecision, ...]
    cashflows: tuple[CashFlow, ...]
    batches: Mapping[CurrencyCode, ConversionBatch]

    @property
    def pending(self) -> tuple[CashFlow, ...]:
        return tuple(cf for b in self.batches.values() for cf in (*b.pending, *b.undated))

    @property
    def is_complete(self) -> bool:
        return all(b.is_complete for b in self.batches.values())


def convert_to_settlement_currency(
    cashflows: Iterable[CashFlow],
    profile: MultiCurrencyProfile | None = None,
    *,
    terms: ConversionPolicy | None = None,
    pool: FXFixingPool | None = None,
    overrides: Mapping[CashFlowId | str, CurrencyCode | str] | None = None,
) -> SettlementCurrencyResult:
    """Resolve each cashflow's settlement currency, then convert where needed.

    ``terms`` supplies the contractual FX terms (date rule, source, fixed
    rates...). Its ``target_currency`` is replaced per group. Without terms,
    conversion fixes on the payment date and treats the target as the settlement
    currency. Unknown ids in ``overrides`` raise, so a mistyped election is not
    silently ignored.
    """
    flows = list(cashflows)
    ov = {CashFlowId(str(k)): v for k, v in (overrides or {}).items()}
    unknown = set(ov) - {cf.cashflow_id for cf in flows}
    if unknown:
        raise CashFlowValidationError(f"Overrides name unknown cashflows: {', '.join(sorted(map(str, unknown)))}")
    decisions = tuple(resolve_settlement_currency(cf, profile, override=ov.get(cf.cashflow_id)) for cf in flows)

    groups: dict[CurrencyCode, list[int]] = {}
    for i, d in enumerate(decisions):
        groups.setdefault(d.settlement_currency, []).append(i)
    out: list[CashFlow | None] = [None] * len(flows)
    batches: dict[CurrencyCode, ConversionBatch] = {}
    for target in sorted(groups, key=str):
        idx = groups[target]
        policy = (
            replace(terms, target_currency=target) if terms is not None
            else ConversionPolicy(target_currency=target, target_role=CurrencyRole.SETTLEMENT)
        )
        batch = convert_cashflows([flows[i] for i in idx], policy, pool=pool)
        batches[target] = batch
        for i, cf in zip(idx, batch.cashflows):
            out[i] = cf
    return SettlementCurrencyResult(decisions, tuple(out), MappingProxyType(batches))
