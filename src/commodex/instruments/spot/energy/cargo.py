"""Cargo particulars and immutable, independently evidenced handover measurements."""

from dataclasses import dataclass

from ....core.calendar.types import TimeInterval
from ...observables.quality.types import CompositionObservation
from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError, SpotValidationError
from ..quantities import QuantityObservation, QuantityStage, transport_loss
from ..references import LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class CargoTerms:
    cargo_id: str
    loading_window: TimeInterval | None = None
    arrival_window: TimeInterval | None = None
    discharge_window: TimeInterval | None = None
    loading_terminal: LocationReference | None = None
    discharge_terminal: LocationReference | None = None
    destination: LocationReference | None = None
    quantity_adjustment_reference: str | None = None
    loss_rule_reference: str | None = None

    def __post_init__(self):
        _text(self.cargo_id, "cargo")
        for window in (self.loading_window, self.arrival_window, self.discharge_window):
            if window is not None and (not isinstance(window, TimeInterval) or window.is_empty()):
                raise SpotValidationError("Supply nonempty cargo windows")
        for point in (self.loading_terminal, self.discharge_terminal, self.destination):
            if point is not None and not isinstance(point, LocationReference):
                raise TypeError("Expected a location reference")
        for ref in (self.quantity_adjustment_reference, self.loss_rule_reference):
            if ref is not None:
                _text(ref, "cargo rule")


@dataclass(frozen=True, slots=True, kw_only=True)
class CargoMeasurements:
    cargo_id: str
    loaded: QuantityObservation | None = None
    discharged: QuantityObservation | None = None
    delivered: QuantityObservation | None = None
    boil_off: QuantityObservation | None = None
    composition: CompositionObservation | None = None

    def __post_init__(self):
        _text(self.cargo_id, "cargo")
        commodities = set()
        for record, expected in (
            (self.loaded, QuantityStage.LOADED), (self.discharged, QuantityStage.DISCHARGED),
            (self.delivered, QuantityStage.DELIVERED), (self.boil_off, QuantityStage.LOST),
        ):
            if record is None:
                continue
            if not isinstance(record, QuantityObservation) or record.quantity_stage != expected:
                raise SpotValidationError(f"Expected {expected} quantity evidence")
            if record.commodity:
                commodities.add(record.commodity)
        if len(commodities) > 1:
            raise SpotValidationError("Conflicting cargo commodities")
        if self.composition is not None and not isinstance(self.composition, CompositionObservation):
            raise TypeError("Expected a composition observation")

    def transport_loss(self):
        """Total measured difference. Reported boil-off is never deducted a second time."""
        if self.loaded is None or self.discharged is None:
            raise MissingSpotInputError("Both handover measurements are required")
        return transport_loss(self.loaded, self.discharged)

    def select(self, cargo, stage):
        if self.cargo_id != cargo.cargo_id:
            raise SpotValidationError("Measurements refer to a different cargo")
        record = {QuantityStage.LOADED: self.loaded, QuantityStage.DISCHARGED: self.discharged,
                  QuantityStage.DELIVERED: self.delivered}.get(QuantityStage(stage))
        if record is None:
            raise MissingSpotInputError(f"No supplied {stage} measurement")
        return record
