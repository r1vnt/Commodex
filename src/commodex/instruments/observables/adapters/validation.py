"""Checks at the external observation boundary."""

from ...specifications.identifiers import _text
from ..identifiers import validate_observable_id
from ..exceptions import ObservationProviderError
from ..types import Observation
from .protocols import ObservationProvider, validate_provider_protocol


class AdapterError(ObservationProviderError):
    """An external observation or provider could not be adapted."""


def validate_provider(provider):
    validate_provider_protocol(provider, ObservationProvider)
    return _text(provider.provider_id, "provider_id")


def validate_observations(observations) -> tuple[Observation, ...]:
    records = tuple(observations)
    seen = set()
    for row, record in enumerate(records, 1):
        if not isinstance(record, Observation):
            raise AdapterError(f"Row {row} requires an Observation")
        if record.observation_id in seen:
            raise AdapterError(f"Duplicate observation ID {record.observation_id!r}")
        seen.add(record.observation_id)
        check = validate_observable_id(record.observable_id)
        if not check.is_valid:
            raise AdapterError(f"Row {row}: {'; '.join(check.errors)}")
    return records
