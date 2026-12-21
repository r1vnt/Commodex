"""Original contractual quantities and explicit replacement agreements."""

from dataclasses import replace

from ....core.calendar.types import UTCTimestamp
from ...observables.quantities.types import MeasurementMethod, QuantityStage
from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError, SpotValidationError
from .measured import known_at, record_id, record_quantity


def contracted_quantity(instrument, *, source, observed_at, basis, conditions=None):
    definition = instrument.get_quantity_definition()
    if definition.quantity is None or not definition.unit:
        raise MissingSpotInputError("No contracted scalar quantity and unit")
    return record_quantity(
        definition.quantity, definition.unit, stage=QuantityStage.CONTRACTED,
        record_id=f"{instrument.instrument_id}/{instrument.version}/contracted",
        source=source, observed_at=observed_at, basis=basis, conditions=conditions,
        method=MeasurementMethod.CONTRACTUAL_TERM, commodity=instrument.commodity.commodity_id,
    )


def modify_contracted_quantity(original, value, *, agreement_reference, agreed_at):
    """Create a new quantity record. The caller retains the original contract history."""
    if original.quantity_stage != QuantityStage.CONTRACTED or UTCTimestamp(agreed_at).value < known_at(original):
        raise SpotValidationError("Expected a prior contractual quantity")
    agreement = _text(agreement_reference, "agreement reference")
    amended = record_quantity(value, original.unit, stage=QuantityStage.CONTRACTED,
        record_id=f"{record_id(original)}/{agreement}", source=agreement, observed_at=agreed_at,
        method=MeasurementMethod.CONTRACTUAL_TERM, basis=original.measurement_basis,
        conditions=original.reference_conditions, commodity=original.commodity, location=original.location,
        interval=original.measurement_interval, reference_date=original.reference_date)
    return replace(amended, metadata={**amended.metadata, "replaces": record_id(original)})
