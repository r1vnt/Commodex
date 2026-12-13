"""Immutable instrument view and the facts needed by its guards."""

from dataclasses import dataclass

from ...specifications.identifiers import InstrumentId, _text
from ..types import LifecycleWindow
from .enums import (
    STATE_TYPES, ContractualState, DeliveryState, ExerciseState, ListingState,
    ObligationState, PaymentState, PricingState, RecordState, SettlementState, TradingState,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentState:
    """A starting snapshot is trusted. Subsequent changes go through guarded replay.

    Set irrelevant cash, pricing or settlement dimensions to NOT_APPLICABLE.
    An empty obligation set starts discharged until a liability is linked.
    """
    instrument_id: InstrumentId
    contractual: ContractualState = ContractualState.CREATED
    listing: ListingState = ListingState.UNLISTED
    trading: TradingState = TradingState.PRE_TRADING
    exercise: ExerciseState = ExerciseState.NOT_APPLICABLE
    pricing: PricingState = PricingState.NOT_STARTED
    delivery: DeliveryState = DeliveryState.NOT_APPLICABLE
    settlement: SettlementState = SettlementState.PENDING
    payment: PaymentState = PaymentState.PENDING
    obligation: ObligationState = ObligationState.DISCHARGED
    record: RecordState = RecordState.ACTIVE
    exercise_window: LifecycleWindow | None = None
    mandatory_fixings: frozenset[str] = frozenset()
    outstanding_obligation_ids: frozenset[str] = frozenset()
    pending_payment_ids: frozenset[str] = frozenset()
    resolved_payment_ids: frozenset[str] = frozenset()
    overdue_payment_ids: frozenset[str] = frozenset()
    listing_required: bool = False

    def __post_init__(self):
        from .validation import validate_state

        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        for key, enum in STATE_TYPES.items():
            object.__setattr__(self, key.value, enum(getattr(self, key.value)))
        for key in ("mandatory_fixings", "outstanding_obligation_ids", "pending_payment_ids",
                    "resolved_payment_ids", "overdue_payment_ids"):
            ids = getattr(self, key)
            if isinstance(ids, str):
                raise TypeError(f"{key} must be an ID collection")
            object.__setattr__(self, key, frozenset(_text(i, key) for i in ids))
        validate_state(self)

    @property
    def has_outstanding_obligations(self) -> bool:
        return self.obligation != ObligationState.DISCHARGED
