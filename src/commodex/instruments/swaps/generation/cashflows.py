"""Cash flows, obligations and exposures, all from the trade.

An instrument alone only knows roles. The trade maps each role to a real
party, so payments, obligations and credit exposures name who owes whom.
Each function resolves once; ``generate_trade_outputs`` returns all three
from a single resolution.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...base.parties import PartyRole
from ..base import SwapTrade
from ..exceptions import SwapValidationError
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs
from ..results.resolved_swap import ResolvedSwap

__all__ = ["TradeOutputs", "generate_cashflows", "generate_trade_outputs", "perspective_role", "resolve_trade"]


def _trade(trade) -> SwapTrade:
    if not isinstance(trade, SwapTrade):
        raise SwapValidationError("Cash flows, obligations and exposures come from a SwapTrade: it maps the "
                                  "swap's payer and receiver roles to parties")
    return trade


def perspective_role(trade: SwapTrade, perspective) -> PartyRole:
    """A role, or the role a party id plays in ``trade``."""
    if isinstance(perspective, PartyRole):
        return perspective
    text = str(getattr(perspective, "party_id", perspective))
    for role, party in trade.parties.items():
        if party.party_id == text:
            return role
    try:
        role = PartyRole(text)
    except ValueError:
        raise SwapValidationError(f"{text} is neither a party to trade {trade.trade_id} nor a role") from None
    if role not in trade.parties:
        raise SwapValidationError(f"{role.value} is not a role of trade {trade.trade_id}")
    return role


def resolve_trade(trade, context, inputs: SwapResolutionInputs | None = None, *, perspective=None) -> ResolvedSwap:
    trade = _trade(trade)
    inputs = inputs or SwapResolutionInputs()
    if perspective is not None:
        inputs = replace(inputs, perspective=perspective_role(trade, perspective))
    return SwapResolutionEngine().resolve(trade, context, inputs)


def generate_cashflows(trade, context, inputs: SwapResolutionInputs | None = None) -> tuple:
    """Payable net settlements and any termination payment, between the trade's parties."""
    return resolve_trade(trade, context, inputs).cashflows


@dataclass(frozen=True, slots=True, kw_only=True)
class TradeOutputs:
    resolved: ResolvedSwap
    cashflows: tuple
    obligations: tuple
    exposures: tuple  # empty unless a perspective was named


def generate_trade_outputs(trade, context, inputs: SwapResolutionInputs | None = None, *,
                           perspective=None) -> TradeOutputs:
    resolved = resolve_trade(trade, context, inputs, perspective=perspective)
    return TradeOutputs(resolved=resolved, cashflows=resolved.cashflows, obligations=resolved.obligations,
                        exposures=resolved.exposures)
