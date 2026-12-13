"""Fixing and price determination lifecycle package (Section 12)."""

from .confirmation import accept_fixing, reject_fixing
from .corrections import get_fixing_correction_chain, record_correction
from .disrupted_fixing import get_disrupted_fixings, record_disrupted_fixing
from .finalisation import finalise_price, is_price_finalised
from .first_fixing import get_first_fixing, schedule_first_fixing_event
from .last_fixing import get_last_fixing, schedule_last_fixing_event
from .missing_fixing import get_missing_fixings, record_missing_fixing
from .observed_fixing import get_received_fixings, record_fixing
from .price_determination import determine_price
from .pricing_windows import (
    PricingWindowSpec,
    close_pricing_window,
    get_pricing_window,
    is_within_pricing_window,
    open_pricing_window,
)
from .provisional import determine_provisional_price
from .publication import record_benchmark_publication
from .scheduled_fixing import (
    create_scheduled_fixings,
    get_expected_fixings,
    get_fixing_progress,
    get_remaining_fixings,
    is_pricing_complete,
    schedule_fixing_events,
)
from .types import (
    DeterminedPriceRecord,
    FixingActionResult,
    FixingEventKind,
    FixingId,
    FixingProgress,
    FixingSlotStatus,
    FixingState,
    ObservedFixingRecord,
    PriceDeterminationStatus,
    PricingWindowId,
    ScheduledFixingSlot,
)
from .validation import validate_fixing_state

__all__ = (
    # Types & enums
    "FixingId",
    "PricingWindowId",
    "FixingEventKind",
    "FixingSlotStatus",
    "PriceDeterminationStatus",
    "ScheduledFixingSlot",
    "ObservedFixingRecord",
    "FixingProgress",
    "DeterminedPriceRecord",
    "FixingState",
    "FixingActionResult",
    # Pricing windows & boundaries
    "PricingWindowSpec",
    "get_pricing_window",
    "is_within_pricing_window",
    "open_pricing_window",
    "close_pricing_window",
    "get_first_fixing",
    "schedule_first_fixing_event",
    "get_last_fixing",
    "schedule_last_fixing_event",
    # Scheduled & observed fixings + Section 12.3 progress API
    "create_scheduled_fixings",
    "schedule_fixing_events",
    "get_expected_fixings",
    "get_received_fixings",
    "get_missing_fixings",
    "get_disrupted_fixings",
    "get_remaining_fixings",
    "get_fixing_progress",
    "is_pricing_complete",
    "is_price_finalised",
    "record_fixing",
    "record_correction",
    "get_fixing_correction_chain",
    # Publication, acceptance, rejection, missing, disrupted
    "record_benchmark_publication",
    "accept_fixing",
    "reject_fixing",
    "record_missing_fixing",
    "record_disrupted_fixing",
    # Price determination, provisional, finalisation
    "determine_price",
    "determine_provisional_price",
    "finalise_price",
    # Validation
    "validate_fixing_state",
)
