"""Adapt an existing pandas DataFrame without importing pandas at module load."""

from .mapping import MappingObservationAdapter
from .validation import AdapterError


class DataFrameObservationAdapter(MappingObservationAdapter):
    def __init__(self, dataframe, *, provider_id="dataframe", columns=None):
        if not dataframe.columns.is_unique:
            raise AdapterError("DataFrame column names must be unique")
        # Convert pandas missing sentinels to None before decoding typed payloads.
        clean = dataframe.astype(object).where(dataframe.notna(), None)
        super().__init__(clean.to_dict(orient="records"), provider_id=provider_id, columns=columns)
