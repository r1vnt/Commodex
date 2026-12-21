"""Supply nominations against Calendar-backed Lifecycle windows and deadlines."""

from enum import StrEnum

from ...lifecycle.nominations import (
    NominationState, NominationWindowSpec, confirm_nomination, get_nomination_revision_chain,
    get_nomination_window, reject_nomination, resolve_nomination_deadline,
    resolve_renomination_deadline, revise_nomination, submit_initial_nomination, submit_renomination,
)
from ...lifecycle.types import LifecycleMetadata
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from .obligations import SpotDeliveryObligation


class NominationPurpose(StrEnum):
    DELIVERY = "delivery"
    LOADING = "loading"
    PIPELINE_CAPACITY = "pipeline_capacity"
    GAS_DAY = "gas_day"
    ELECTRICITY_SCHEDULE = "electricity_schedule"


def nomination_state(obligation: SpotDeliveryObligation, *, period=None, convention=None):
    state = obligation.state
    if state.delivery_periods and period not in state.delivery_periods:
        raise SpotValidationError("Select an applicable delivery period")
    return NominationState(
        instrument_id=state.instrument_id, contracted_quantity=state.contracted_quantity,
        quantity_unit=state.quantity_unit, delivery_point=obligation.locations.commercial.location_id,
        delivery_period=period, convention=convention,
        metadata=LifecycleMetadata(attributes={"obligation_id": state.obligation_id}),
    )


def record_nomination(state: NominationState, *, purpose: NominationPurpose,
                      window: NominationWindowSpec, nomination_id, nominating_party_id,
                      nominated_quantity, submitted_at, source_id, deadline=None, gate_spec=None,
                      supersedes=None, third_party_reference=None, schedule_reference=None):
    if window.instrument_id != state.instrument_id or (
        window.delivery_point and window.delivery_point != state.delivery_point
    ):
        raise SpotValidationError("Inapplicable nomination window")
    if window.is_renomination != (supersedes is not None):
        raise SpotValidationError("Wrong window for nomination or renomination")
    metadata = {"purpose": NominationPurpose(purpose).value, "window_id": window.window_id}
    if third_party_reference is not None:
        metadata["third_party_reference"] = _text(third_party_reference, "third party reference")
    if schedule_reference is not None:
        metadata["schedule_reference"] = _text(schedule_reference, "schedule")
    inputs = dict(
        nomination_id=nomination_id, nominating_party_id=nominating_party_id,
        nominated_quantity=nominated_quantity, submitted_at=submitted_at, source_id=_text(source_id, "source"),
        window_spec=window, deadline=deadline, gate_spec=gate_spec, metadata=metadata,
    )
    if supersedes is not None:
        if not any(item.nomination_id == supersedes for item in state.nominations):
            raise SpotValidationError("Unknown prior nomination")
        return submit_renomination(state, supersedes_nomination_id=supersedes, **inputs)
    return submit_initial_nomination(state, **inputs)


__all__ = [
    "NominationPurpose", "nomination_state", "record_nomination", "NominationState",
    "NominationWindowSpec", "confirm_nomination", "get_nomination_revision_chain",
    "get_nomination_window", "reject_nomination", "resolve_nomination_deadline",
    "resolve_renomination_deadline", "revise_nomination",
]
