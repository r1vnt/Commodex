"""Nomination proposals and confirmations are separate contractual records."""

from ...observables.quantities.types import MeasurementMethod, QuantityStage
from ..exceptions import SpotValidationError
from ....core.calendar.types import UTCTimestamp
from .measured import known_at, record_quantity
from .tolerances import OptionHolder


def nominate_quantity(contracted, value, *, tolerance, by, record_id, source, observed_at):
    if UTCTimestamp(observed_at).value < known_at(contracted):
        raise SpotValidationError("A nomination cannot rely on a later agreement")
    if tolerance.election_holder is None or OptionHolder(by) != tolerance.election_holder:
        raise SpotValidationError("The party has no contractual election right")
    proposed = record_quantity(
        value, contracted.unit, stage=QuantityStage.NOMINATED, record_id=record_id, source=source,
        observed_at=observed_at, method=MeasurementMethod.NOMINATION_SCHEDULE, basis=contracted.measurement_basis,
        conditions=contracted.reference_conditions, commodity=contracted.commodity, location=contracted.location,
        interval=contracted.measurement_interval, reference_date=contracted.reference_date,
    )
    if not tolerance.evaluate(contracted, proposed).within_tolerance:
        raise SpotValidationError("Nomination exceeds the contractual tolerance")
    return proposed


def confirmed_quantity(value, unit, **details):
    return record_quantity(value, unit, stage=QuantityStage.CONFIRMED, **details)
