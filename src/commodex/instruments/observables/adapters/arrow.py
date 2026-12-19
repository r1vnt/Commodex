"""Arrow tables, batches and record batch readers."""

from .mapping import MappingObservationAdapter
from .validation import AdapterError


def _arrow_rows(source):
    if hasattr(source, "to_batches"):
        batches = source.to_batches()
    elif hasattr(source, "to_pylist"):
        batches = (source,)
    else:
        batches = source
    for batch in batches:
        names = batch.schema.names
        if len(set(names)) != len(names):
            raise AdapterError("Arrow field names must be unique")
        yield from batch.to_pylist()


class ArrowObservationAdapter(MappingObservationAdapter):
    def __init__(self, source, *, provider_id="arrow", columns=None):
        super().__init__(_arrow_rows(source), provider_id=provider_id, columns=columns)
