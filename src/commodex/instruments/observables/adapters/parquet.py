"""Local Parquet data via optional PyArrow, decoded in record batches."""

from pathlib import Path

from .arrow import ArrowObservationAdapter


class ParquetObservationAdapter(ArrowObservationAdapter):
    def __init__(self, source, *, provider_id="parquet", columns=None, batch_size=65536):
        try:
            from pyarrow.parquet import ParquetFile
        except ImportError as exc:
            raise ImportError("Parquet observations require the optional pyarrow dependency") from exc
        file = source if hasattr(source, "read") else Path(source)
        with ParquetFile(file) as dataset:
            super().__init__(dataset.iter_batches(batch_size=batch_size), provider_id=provider_id, columns=columns)
