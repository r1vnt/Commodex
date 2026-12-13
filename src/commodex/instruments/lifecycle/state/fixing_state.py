"""Project required observations and confirmed prices."""

from ..fixing.types import FixingState
from .enums import PricingState


def fixing_state(fixings: FixingState):
    missing = frozenset(slot.fixing_id for slot in fixings.scheduled_fixings
                        if slot.status not in ("accepted", "corrected")
                        and slot.metadata.get("mandatory", True))
    if fixings.final_price is not None:
        return PricingState.FINALISED, missing
    if fixings.determined_prices:
        return PricingState.PROVISIONAL, missing
    if fixings.window_open or fixings.observations:
        return PricingState.IN_PROGRESS, missing
    return PricingState.NOT_STARTED, missing
