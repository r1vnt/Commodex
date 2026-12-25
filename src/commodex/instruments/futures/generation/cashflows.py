"""Settlements and cash flows of a holding.

An instrument alone has no direction or quantity, so it cannot owe money:
every cash flow comes from a holding. The holding's account is resolved
against its position ledger (supplied, or from the context's trade
provider), and the holding must agree with that ledger at its own time.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...cashflows.base import CashFlow
from ...cashflows.references import PartyReference
from ..base import FuturesHolding
from ..exceptions import FuturesValidationError
from ..resolution.engine import FuturesResolutionInputs, gather_inputs, resolve_future
from ..results.resolved_future import ResolvedFuture
from ..results.settlement_result import SettlementChainResult

__all__ = ["HoldingOutputs", "generate_cashflows", "generate_holding_outputs", "generate_settlements",
           "resolve_holding_future"]


def resolve_holding_future(holding: FuturesHolding, context, inputs: FuturesResolutionInputs | None = None
                           ) -> ResolvedFuture:
    """The resolution of the holding's account in the holding's contract.

    The holding is checked against the ledger at ``holding.as_of`` with what
    is known at the cutoff, so a holding built from other records cannot
    silently produce another account's payments.
    """
    if not isinstance(holding, FuturesHolding):
        raise FuturesValidationError("Cash flows come from a FuturesHolding; a contract alone owes nothing")
    if holding.as_of > context.cutoff:
        raise FuturesValidationError("The holding is dated after the knowledge cutoff")
    account = str(holding.account_id)
    supplied = replace(inputs or FuturesResolutionInputs(), account_id=account)
    full = gather_inputs(holding.instrument, context, supplied)
    if full.ledger is None:
        raise FuturesValidationError("Generating a holding's settlements needs its position ledger: supply it in "
                                     "the inputs or through a trade provider")
    derived = full.ledger.holding(account, holding.instrument, holding.as_of, known_at=context.cutoff)
    if (derived.long_contracts, derived.short_contracts) != (holding.long_contracts, holding.short_contracts):
        raise FuturesValidationError(
            f"Holding {holding.holding_id} ({holding.long_contracts} long, {holding.short_contracts} short) does not "
            f"match the ledger ({derived.long_contracts} long, {derived.short_contracts} short) at "
            f"{holding.as_of.isoformat()}")
    if full.holder is None:
        full = replace(full, holder=PartyReference(party_id=account, role="holder"))
    return resolve_future(holding.instrument, context, full)


def generate_settlements(holding: FuturesHolding, context, inputs: FuturesResolutionInputs | None = None
                         ) -> SettlementChainResult:
    """The holding's settlement chain: every price, revision, correction and variation payment."""
    return resolve_holding_future(holding, context, inputs).settlement


def generate_cashflows(holding: FuturesHolding, context, inputs: FuturesResolutionInputs | None = None
                       ) -> tuple[CashFlow, ...]:
    """Variation, corrections and delivery invoice or substitution payments, in order."""
    return resolve_holding_future(holding, context, inputs).cashflows


@dataclass(frozen=True, slots=True, kw_only=True)
class HoldingOutputs:
    """Everything a holding generates, from one resolution."""

    resolved: ResolvedFuture
    payoff: object  # payoffs.linear.futures.FuturesPayoff

    @property
    def settlements(self) -> SettlementChainResult:
        return self.resolved.settlement

    @property
    def cashflows(self) -> tuple[CashFlow, ...]:
        return self.resolved.cashflows

    @property
    def obligations(self) -> tuple:
        return self.resolved.obligations

    @property
    def exposures(self) -> tuple:
        return self.resolved.exposures


def generate_holding_outputs(holding: FuturesHolding, context, inputs: FuturesResolutionInputs | None = None
                             ) -> HoldingOutputs:
    """Settlements, cash flows, obligations, exposures and payoff with a single resolution."""
    from .payoffs import holding_payoff

    return HoldingOutputs(resolved=resolve_holding_future(holding, context, inputs), payoff=holding_payoff(holding))
