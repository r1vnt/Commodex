"""Settlement eligibility is independent of tradeability."""

from .types import InstrumentState


def is_settleable(state: InstrumentState) -> bool:
    return state.record == "active" and state.settlement in ("pending", "provisional", "due", "partial")
