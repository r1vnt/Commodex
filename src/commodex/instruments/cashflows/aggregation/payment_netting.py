"""Run contractual payment netting across a portfolio covered by several agreements.

:func:`~.netting.execute_netting` nets under exactly one agreement per call.
A real book is covered by many: an ISDA with one bank, a clearing house's rules,
a physical master agreement with a utility. This module routes each cashflow to
the one agreement that governs it, runs :func:`execute_netting` once per
agreement, and keeps every flow that no agreement covers apart so that it
settles gross.

Routing is explicit and never inferred from the counterparty:

1. a cashflow whose ``metadata.agreement_reference`` names a rule goes to that rule;
2. otherwise a cashflow cleared at a house goes to the CLEARING rule for that
   house, if there is exactly one;
3. otherwise it is uncovered.

:func:`netting_benefit` then compares the gross and netted payment counts and
amounts, which is the usual way to report what netting saves.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ..base import CashFlow
from ..exceptions import IncompatibleNettingError
from ..identifiers import AgreementId, CurrencyCode
from ..references import PartyReference
from .enums import NettingType
from .netting import NettingAgreementRule, NettingExclusion, NettingResult, execute_netting

__all__ = [
    "NettingBenefit",
    "PaymentNettingRun",
    "netting_benefit",
    "route_by_agreement",
    "run_payment_netting",
]

_ZERO = Decimal("0")


def _check_rules(rules: Sequence[NettingAgreementRule]) -> tuple[NettingAgreementRule, ...]:
    out = tuple(rules)
    seen: set[AgreementId] = set()
    for rule in out:
        if not isinstance(rule, NettingAgreementRule):
            raise TypeError(f"Expected NettingAgreementRule, got {type(rule).__name__}")
        if rule.netting_type is NettingType.SAME_CURRENCY_ARITHMETIC:
            raise IncompatibleNettingError(
                f"Agreement {rule.agreement_id!s} uses reporting-only arithmetic netting; "
                "payment netting needs a contractual netting type",
            )
        if rule.agreement_id in seen:
            raise IncompatibleNettingError(f"Duplicate netting agreement {rule.agreement_id!s}")
        seen.add(rule.agreement_id)
    return out


def route_by_agreement(
    cashflows: Iterable[CashFlow],
    rules: Sequence[NettingAgreementRule],
) -> tuple[Mapping[AgreementId, tuple[CashFlow, ...]], tuple[CashFlow, ...]]:
    """Split cashflows into ``(by agreement id, uncovered)``.

    Every rule appears in the mapping, possibly with no cashflows. A cashflow
    whose agreement reference names an agreement not in ``rules`` is uncovered:
    an agreement nobody supplied cannot be enforced.
    """
    checked = _check_rules(rules)
    by_id = {rule.agreement_id: rule for rule in checked}
    clearing: dict[str, list[NettingAgreementRule]] = {}
    for rule in checked:
        if rule.netting_type is NettingType.CLEARING and rule.clearing_house_id is not None:
            clearing.setdefault(str(rule.clearing_house_id), []).append(rule)

    routed: dict[AgreementId, list[CashFlow]] = {rule.agreement_id: [] for rule in checked}
    uncovered: list[CashFlow] = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        ref = cf.metadata.agreement_reference
        if ref is not None:
            if ref.agreement_id in by_id:
                routed[ref.agreement_id].append(cf)
            else:
                uncovered.append(cf)
            continue
        house = cf.metadata.clearing_house_id
        candidates = clearing.get(str(house), []) if house is not None else []
        if len(candidates) == 1:
            routed[candidates[0].agreement_id].append(cf)
        elif len(candidates) > 1:
            raise IncompatibleNettingError(
                f"Cashflow {cf.cashflow_id!s} matches several clearing agreements for {house!s}; "
                "set its agreement_reference",
                cashflow_id=cf.cashflow_id,
            )
        else:
            uncovered.append(cf)
    return MappingProxyType({k: tuple(v) for k, v in routed.items()}), tuple(uncovered)


@dataclass(frozen=True, slots=True)
class PaymentNettingRun:
    """Netting results per agreement, plus flows that settle gross.

    ``gross_settlement`` holds every cashflow that still settles gross: uncovered
    flows and flows an agreement excluded.
    """

    results: Mapping[AgreementId, NettingResult]
    uncovered: tuple[CashFlow, ...]
    excluded: tuple[CashFlow, ...]

    @property
    def exclusions(self) -> tuple[NettingExclusion, ...]:
        return tuple(e for r in self.results.values() for e in r.exclusions)

    @property
    def net_instructions(self):
        return tuple(i for r in self.results.values() for i in r.net_instructions)

    @property
    def gross_settlement(self) -> tuple[CashFlow, ...]:
        return self.uncovered + self.excluded


def run_payment_netting(
    cashflows: Iterable[CashFlow],
    rules: Sequence[NettingAgreementRule],
    *,
    perspective_party: PartyReference | None = None,
    instruction_id_prefix: str = "NET",
) -> PaymentNettingRun:
    """Route, then net under each agreement with its own netting type.

    Instruction ids are prefixed per agreement (``NET:<agreement>``), so they
    stay unique across the run. Agreements with no routed cashflows are skipped.
    """
    flows = list(cashflows)
    routed, uncovered = route_by_agreement(flows, rules)
    rule_by_id = {rule.agreement_id: rule for rule in rules}
    results: dict[AgreementId, NettingResult] = {}
    excluded: list[CashFlow] = []
    for agreement_id, members in routed.items():
        if not members:
            continue
        rule = rule_by_id[agreement_id]
        result = execute_netting(
            members,
            netting_type=rule.netting_type,
            agreement_rule=rule,
            perspective_party=perspective_party,
            instruction_id_prefix=f"{instruction_id_prefix}:{agreement_id}",
        )
        results[agreement_id] = result
        out_ids = {e.cashflow_id for e in result.exclusions}
        excluded.extend(cf for cf in members if cf.cashflow_id in out_ids)
    return PaymentNettingRun(MappingProxyType(results), uncovered, tuple(excluded))


@dataclass(frozen=True, slots=True)
class NettingBenefit:
    """Payments and amounts in one currency before and after netting."""

    currency: CurrencyCode
    gross_payment_count: int
    net_payment_count: int
    gross_amount: Decimal
    net_amount: Decimal

    @property
    def payments_avoided(self) -> int:
        return self.gross_payment_count - self.net_payment_count

    @property
    def amount_reduction(self) -> Decimal:
        return self.gross_amount - self.net_amount

    @property
    def reduction_ratio(self) -> Decimal:
        """Share of the gross amount that no longer moves, from 0 to 1."""
        if self.gross_amount == _ZERO:
            return _ZERO
        return self.amount_reduction / self.gross_amount


def netting_benefit(run: PaymentNettingRun) -> Mapping[CurrencyCode, NettingBenefit]:
    """Compare settlement before and after netting, per currency.

    Before netting, every non-zero cashflow is a payment of its full amount.
    After netting, each non-zero net instruction is one payment, and flows that
    still settle gross count as before. Cashflows without an amount are left out
    of both sides.
    """
    acc: dict[CurrencyCode, list] = {}

    def row(ccy: CurrencyCode) -> list:
        return acc.setdefault(ccy, [0, 0, _ZERO, _ZERO])

    for result in run.results.values():
        for instr in result.net_instructions:
            r = row(instr.currency)
            for cf in instr.gross_cashflows:
                if cf.amount.value:
                    r[0] += 1
                    r[2] += cf.amount.value
            if instr.net_amount != _ZERO:
                r[1] += 1
                r[3] += abs(instr.net_amount)
    for cf in run.gross_settlement:
        if cf.amount.value:
            r = row(cf.currency)
            r[0] += 1
            r[1] += 1
            r[2] += cf.amount.value
            r[3] += cf.amount.value
    return MappingProxyType({
        ccy: NettingBenefit(ccy, *vals) for ccy, vals in sorted(acc.items(), key=lambda kv: str(kv[0]))
    })
