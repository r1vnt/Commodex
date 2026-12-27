"""Back-to-back swaps: a client swap and a hedge swap, linked but independent.

The intermediary faces the client on one swap and a hedge provider on the
other. The two contracts keep their own counterparties, agreements and
payment dates. Matching terms do not cancel either contract, and amounts on
one are never netted against the other: each is settled and closed on its
own. The link records the relationship, and the intermediary's remaining
exposure across both is reported (a mismatch is information, not an error).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...base.types import PartyReference
from ..base import SwapTrade
from ..exceptions import InvalidSwapPackageError
from ..lifecycle.compression import ExposureDifference, remaining_exposure

__all__ = ["BackToBack", "link_back_to_back"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BackToBack:
    link_id: str
    intermediary: PartyReference
    client_trade: SwapTrade
    hedge_trade: SwapTrade
    linked_at: datetime
    unhedged_volume: tuple[ExposureDifference, ...]  # the intermediary's floating volume left open
    fixed_margin: tuple[ExposureDifference, ...]  # the intermediary's net fixed amounts, e.g. its spread

    @property
    def fully_hedged(self) -> bool:
        return not self.unhedged_volume

    @property
    def nets_across_contracts(self) -> bool:
        """Always False: the two contracts settle separately."""
        return False


def _counterparty(trade: SwapTrade, intermediary: PartyReference) -> PartyReference:
    ids = {p.party_id: p for p in trade.parties.values()}
    if intermediary.party_id not in ids:
        raise InvalidSwapPackageError(f"Trade {trade.trade_id} does not involve {intermediary.party_id}")
    return next(p for pid, p in ids.items() if pid != intermediary.party_id)


def link_back_to_back(*, link_id: str, intermediary: PartyReference, client_trade: SwapTrade,
                      hedge_trade: SwapTrade, linked_at: datetime, as_of: date | None = None) -> BackToBack:
    """Record that ``hedge_trade`` hedges ``client_trade`` for ``intermediary``.

    The client and the hedge provider must be different parties, and the two
    trades different contracts. Exposure is measured from ``as_of`` (the
    client swap's effective date by default).
    """
    if linked_at.tzinfo is None:
        raise InvalidSwapPackageError("linked_at must be timezone-aware")
    if client_trade.trade_id == hedge_trade.trade_id or \
            client_trade.instrument.instrument_id == hedge_trade.instrument.instrument_id:
        raise InvalidSwapPackageError("A back-to-back links two separate contracts")
    client, provider = _counterparty(client_trade, intermediary), _counterparty(hedge_trade, intermediary)
    if client.party_id == provider.party_id:
        raise InvalidSwapPackageError("The client and the hedge provider are different parties; "
                                      "two opposite trades with one party are not a back-to-back")
    start = as_of or client_trade.instrument.effective_date
    volumes, fixed = remaining_exposure((client_trade, hedge_trade), effective_date=start)
    mine = intermediary.party_id
    unhedged = _residual(volumes, mine, "volume")
    margin = _residual(fixed, mine, "fixed_amount")
    return BackToBack(link_id=link_id, intermediary=intermediary, client_trade=client_trade, hedge_trade=hedge_trade,
                      linked_at=linked_at, unhedged_volume=unhedged, fixed_margin=margin)


def _residual(exposure, party_id: str, measure: str) -> tuple[ExposureDifference, ...]:
    out = []
    for (party, reference, unit, start, end), value in sorted(exposure.items(), key=lambda kv: tuple(map(str, kv[0]))):
        if party == party_id and value:
            out.append(ExposureDifference(party_id=party, measure=measure, reference=reference, unit=unit,
                                          period_start=start, period_end=end, before=Decimal(0), after=value))
    return tuple(out)
