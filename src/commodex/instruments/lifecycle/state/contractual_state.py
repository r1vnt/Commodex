"""Contract and record state do not imply performance."""

from .types import InstrumentState


def is_matured(state: InstrumentState) -> bool:
    return state.contractual == "matured"


def is_terminated(state: InstrumentState) -> bool:
    return state.contractual == "terminated"


def is_complete(state: InstrumentState) -> bool:
    return (
        state.contractual in ("matured", "terminated")
        and not state.has_outstanding_obligations
        and state.exercise in ("not_applicable", "exercised", "lapsed")
        and state.pricing in ("not_applicable", "finalised")
        and state.delivery in ("not_applicable", "complete")
        and state.settlement in ("not_applicable", "complete")
        and state.payment in ("not_applicable", "paid")
    )
