"""Listing eligibility is optional for bilateral markets."""

from .types import InstrumentState


def listing_permits_trading(state: InstrumentState) -> bool:
    return state.listing == "listed" or (state.listing == "unlisted" and not state.listing_required)


def is_tradeable(state: InstrumentState, *, closing: bool = False) -> bool:
    return (
        state.record == "active" and state.contractual != "terminated"
        and listing_permits_trading(state)
        and (state.trading == "open" or (closing and state.trading == "close_only"))
    )
