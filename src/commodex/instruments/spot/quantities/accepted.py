"""Performance balances require an explicit fulfilment record."""

from dataclasses import replace
from decimal import Decimal

from ....core.units import Q_
from ...observables.enums import ObservationOrigin, ObservationStatus
from ...observables.quantities.base import compute_outstanding_quantity
from ...observables.quantities.types import QuantityStage
from ..exceptions import SpotValidationError
from .measured import derived, known_at, record_id, record_quantity


def accepted_quantity(value, unit, **details):
    return record_quantity(value, unit, stage=QuantityStage.ACCEPTED, **details)


def rejected_quantity(value, unit, **details):
    return record_quantity(value, unit, stage=QuantityStage.REJECTED, **details)


def _balance(original, fulfilled, stage):
    if fulfilled.status == ObservationStatus.WITHDRAWN:
        raise SpotValidationError("A withdrawn quantity cannot establish performance")
    if (original.commodity != fulfilled.commodity or original.measurement_basis != fulfilled.measurement_basis
            or original.reference_conditions != fulfilled.reference_conditions):
        raise SpotValidationError("Incompatible commodity or measurement conditions")
    difference = compute_outstanding_quantity(original, fulfilled).value
    if stage == QuantityStage.LOST and difference < 0:
        raise SpotValidationError("A discharge gain is not a transport loss")
    result = derived(original, Q_(max(Decimal(0), difference), original.unit), stage,
                     rule=stage.value, fulfilled_by=record_id(fulfilled), variance=-difference)
    origin = result.origin
    if fulfilled.origin in (ObservationOrigin.ESTIMATED, ObservationOrigin.SIMULATED, ObservationOrigin.FORECAST):
        origin = fulfilled.origin
    return replace(result, origin=origin, observed_at=max(original.observed_at, fulfilled.observed_at),
                   published_at=max(known_at(original), known_at(fulfilled)))


def remaining_quantity(contracted, fulfilled):
    if contracted.quantity_stage != QuantityStage.CONTRACTED or fulfilled.quantity_stage not in {
        QuantityStage.ACCEPTED, QuantityStage.DELIVERED, QuantityStage.DISCHARGED,
    }:
        raise SpotValidationError("Expected a contract and explicit fulfilment quantity")
    return _balance(contracted, fulfilled, QuantityStage.REMAINING)


def transport_loss(loaded, discharged):
    if loaded.quantity_stage != QuantityStage.LOADED or discharged.quantity_stage != QuantityStage.DISCHARGED:
        raise SpotValidationError("Expected loaded and discharged quantities")
    return _balance(loaded, discharged, QuantityStage.LOST)
