"""The payoff definition of a holding, from the shared Payoffs engine.

A holding's settlement over one period is the shared ``FuturesPayoff``:
contracts × multiplier × (settlement − prior settlement), signed by
direction. Prior variation is always treated as settled, so the entry price
is never discharged again at expiry. An instrument alone has no payoff.
"""

from __future__ import annotations

from ...payoffs.linear.base import LinearDirection
from ...payoffs.linear.futures import FuturesPayoff
from ..base import FuturesHolding
from ..exceptions import FuturesValidationError

__all__ = ["holding_payoff", "payoff_keys"]


def payoff_keys(instrument) -> tuple[str, str]:
    """The observation keys of the settlement price and the prior settlement price."""
    iid = str(instrument.instrument_id)
    return f"{iid}:settlement", f"{iid}:prior_settlement"


def holding_payoff(holding: FuturesHolding) -> FuturesPayoff:
    """The one-period variation payoff of the holding's net contracts, in quoted prices."""
    if not isinstance(holding, FuturesHolding):
        raise FuturesValidationError("A payoff needs a FuturesHolding; a contract alone has no direction")
    economics = holding.instrument.economics
    settlement, prior = payoff_keys(holding.instrument)
    net = holding.net_contracts
    return FuturesPayoff(payoff_id=f"{holding.holding_id}:variation", settlement_price_key=settlement,
                         prior_settlement_key=prior, contract_count=abs(net),
                         contract_multiplier=economics.multiplier, prior_variation_settled=True,
                         direction=LinearDirection.SHORT if net < 0 else LinearDirection.LONG,
                         currency=economics.currency, price_unit=economics.quotation_unit)
