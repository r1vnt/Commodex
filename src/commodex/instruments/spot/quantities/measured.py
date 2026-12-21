"""Spot records extend Observables through immutable record and revision metadata."""

from dataclasses import replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...observables.enums import ObservationOrigin, ObservationStatus
from ...observables.quantities.quantity_corrections import apply_quantity_correction
from ...observables.quantities.types import (
    MeasurementBasis, MeasurementMethod, QuantityObservation, QuantityProvenanceKind, QuantityStage,
)
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError


def record_quantity(value, unit, *, stage, record_id, source, observed_at: datetime, method,
                    basis, conditions=None, interval=None, commodity=None, location=None,
                    published_at=None, estimated=False, reference_date=None) -> QuantityObservation:
    """An unsigned quantity with a named source. Times are normalised by Observables."""
    stage = QuantityStage(stage)
    contractual = stage in (QuantityStage.CONTRACTED, QuantityStage.MINIMUM, QuantityStage.MAXIMUM)
    if observed_at is None or type(estimated) is not bool:
        raise SpotValidationError("Supply a measurement timestamp and a boolean estimate flag")
    return QuantityObservation(
        quantity=Q_(_exact_decimal(value, "quantity"), _text(unit, "unit")), quantity_stage=stage,
        provenance_kind=(QuantityProvenanceKind.CONTRACTUAL_TERM if contractual else
                         QuantityProvenanceKind.EXTERNAL_OBSERVED),
        measurement_method=MeasurementMethod(method), measurement_basis=MeasurementBasis(basis),
        source_reference=_text(source, "source"), observed_at=observed_at, published_at=published_at,
        reference_conditions=conditions, measurement_interval=interval, commodity=commodity, location=location,
        origin=ObservationOrigin.ESTIMATED if estimated else ObservationOrigin.OBSERVED,
        reference_date=reference_date, metadata={"record_id": _text(record_id, "record ID")},
    )


def record_id(record):
    return _text(record.metadata.get("record_id") or record.observable_id, "quantity record ID")


def known_at(record):
    if record.observed_at is None:
        raise SpotValidationError("Missing quantity timestamp")
    return max(record.observed_at, record.published_at or record.observed_at)


def correct_measurement(original, value, *, revision_id, revised_at, reason):
    """Return the corrected observation with an explicit link to its predecessor."""
    revision_id = _text(revision_id, "revision ID")
    if revision_id == record_id(original) or UTCTimestamp(revised_at).value < known_at(original):
        raise SpotValidationError("Invalid quantity revision ID or time")
    correction = apply_quantity_correction(
        original, corrected_quantity=_exact_decimal(value, "corrected quantity"),
        revised_at=revised_at, reason=_text(reason, "correction reason"),
    )
    result = correction.corrected_observation
    return replace(result, metadata={**result.metadata, "record_id": revision_id, "supersedes": record_id(original)})


def derived(record, quantity, stage, *, rule, basis=None, **details):
    """Retain the source observation and explicit calculation inputs for downstream audit."""
    _exact_decimal(str(quantity.magnitude), "derived quantity")
    if record.status == ObservationStatus.WITHDRAWN:
        raise SpotValidationError("Cannot use a withdrawn quantity")
    metadata = {k: v for k, v in record.metadata.items() if k != "supersedes"}
    parent = record_id(record)
    return replace(
        record, quantity=quantity, quantity_stage=stage, measurement_basis=basis or record.measurement_basis,
        origin=record.origin if record.origin in (ObservationOrigin.ESTIMATED, ObservationOrigin.SIMULATED,
                                                  ObservationOrigin.FORECAST) else ObservationOrigin.CALCULATED,
        provenance_kind=QuantityProvenanceKind.DERIVED_RECONCILIATION,
        metadata={**metadata, "record_id": f"{parent}/{rule}", "input_id": parent, "rule": rule,
                  "input_value": str(record.value), "input_unit": record.unit, **details},
    )
