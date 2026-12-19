"""Columnar and optional NumPy reductions of already selected, homogeneous observations (Section 54).

Inputs must already share an ordered schedule, denomination and measurement
basis. This layer performs no selection, imputation, unit conversion or FX.
Binary64 is for analytical/vectorised workloads; use exact ``Decimal``
aggregation at contractual settlement boundaries.

Precision Policy:
    Compare binary64 means and reductions against scalar ``Decimal`` reference
    results with absolute tolerance ``BINARY64_PARITY_TOLERANCE * max(1, max|x|)``
    (where ``BINARY64_PARITY_TOLERANCE = 1e-12``), including means close to zero
    through cancellation.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..exceptions import InvalidObservationValueError, MissingObservationError

if TYPE_CHECKING:
    from numpy import ndarray

__all__ = (
    "BINARY64_PARITY_TOLERANCE",
    "ColumnarObservationSeries",
    "NumericPath",
)

BINARY64_PARITY_TOLERANCE: float = 1e-12


def _read_dense_float64_bytes(data: Iterable[Any], name: str) -> tuple[bytes, int]:
    """Validate and pack a dense 1-D finite real sequence into immutable IEEE-754 binary64 bytes."""
    buf = array("d")
    for item in data:
        if item is None:
            raise MissingObservationError(f"Missing {name}")
        if isinstance(item, bool):
            raise InvalidObservationValueError(f"Boolean value is not valid for numerical column {name}")
        try:
            val = float(item)
        except (TypeError, ValueError) as exc:
            raise InvalidObservationValueError(f"Non-numeric value in {name}") from exc
        if math.isnan(val):
            raise MissingObservationError(f"Missing {name}")
        if not math.isfinite(val):
            raise InvalidObservationValueError(f"Non-finite {name}")
        buf.append(val)
    if not buf:
        raise InvalidObservationValueError(f"Expected a nonempty real numerical column for {name}")
    return buf.tobytes(), len(buf)


def _column(data, name):
    import numpy as np

    if np.ma.isMaskedArray(data) and np.any(np.ma.getmaskarray(data)):
        raise MissingObservationError(f"Missing {name}")
    raw = np.asarray(data)
    if raw.ndim != 1 or not raw.size or raw.dtype.kind not in "iuf":
        raise InvalidObservationValueError(f"Expected a nonempty real numerical column for {name}")
    values = np.asarray(raw, dtype=np.float64)
    if np.isnan(values).any():
        raise MissingObservationError(f"Missing {name}")
    if not np.isfinite(values).all():
        raise InvalidObservationValueError(f"Non-finite {name}")
    # Bytes-backed views cannot be made writeable by a consumer or source mutation.
    return np.frombuffer(values.tobytes(), dtype=np.float64)


@dataclass(frozen=True, slots=True, eq=False, init=False)
class ColumnarObservationSeries:
    """Zero-dependency immutable binary64 columnar batch representation (Section 54).

    Avoids materialising millions of Python ``Observation`` objects for large
    analytical workloads (e.g. sub-hourly power series or simulated paths) while
    remaining deeply immutable (backed by read-only ``bytes`` / ``memoryview``)
    and lazily interoperable with NumPy, Pandas, Arrow, and Parquet.
    """

    unit: str
    currency: str | None
    observable_reference: str | None
    _values_bytes: bytes
    _weights_bytes: bytes | None
    _timestamps_ns: bytes | None
    _length: int

    def __init__(
        self,
        values: Iterable[Any],
        *,
        unit: str,
        weights: Iterable[Any] | None = None,
        timestamps_ns: Iterable[int] | None = None,
        currency: str | None = None,
        observable_reference: str | None = None,
    ) -> None:
        if not isinstance(unit, str) or not unit.strip():
            raise InvalidObservationValueError("A common unit is required")
        val_bytes, n = _read_dense_float64_bytes(values, "values")

        w_bytes: bytes | None = None
        if weights is not None:
            w_bytes, wn = _read_dense_float64_bytes(weights, "weights")
            if wn != n:
                raise InvalidObservationValueError("Expected aligned weights matching values length")
            w_view = memoryview(w_bytes).cast("d")
            if min(w_view) < 0.0 or max(w_view) == 0.0:
                raise InvalidObservationValueError("Expected nonnegative weights with positive total")

        ts_bytes: bytes | None = None
        if timestamps_ns is not None:
            ts_arr = array("q")
            for t in timestamps_ns:
                if isinstance(t, bool) or not isinstance(t, int):
                    raise InvalidObservationValueError("timestamps_ns entries must be integers")
                ts_arr.append(t)
            if len(ts_arr) != n:
                raise InvalidObservationValueError("Expected aligned timestamps_ns matching values length")
            ts_bytes = ts_arr.tobytes()

        object.__setattr__(self, "unit", unit.strip())
        object.__setattr__(self, "currency", currency.strip().upper() if isinstance(currency, str) and currency.strip() else None)
        object.__setattr__(self, "observable_reference", observable_reference.strip() if isinstance(observable_reference, str) and observable_reference.strip() else None)
        object.__setattr__(self, "_values_bytes", val_bytes)
        object.__setattr__(self, "_weights_bytes", w_bytes)
        object.__setattr__(self, "_timestamps_ns", ts_bytes)
        object.__setattr__(self, "_length", n)

    def __len__(self) -> int:
        return self._length

    @property
    def values(self) -> memoryview:
        """Read-only IEEE-754 binary64 ``memoryview`` of values."""
        return memoryview(self._values_bytes).cast("d")

    @property
    def weights(self) -> memoryview | None:
        """Read-only IEEE-754 binary64 ``memoryview`` of weights, or None."""
        return None if self._weights_bytes is None else memoryview(self._weights_bytes).cast("d")

    @property
    def timestamps_ns(self) -> memoryview | None:
        """Read-only int64 ``memoryview`` of UTC nanosecond timestamps, or None."""
        return None if self._timestamps_ns is None else memoryview(self._timestamps_ns).cast("q")

    @classmethod
    def from_observations(cls, observations: Sequence[Any], *, unit: str | None = None) -> ColumnarObservationSeries:
        """Pack a homogeneous sequence of ``Observation`` or ``PathPoint`` records into a columnar buffer."""
        seq = tuple(observations)
        if not seq:
            raise InvalidObservationValueError("Cannot build ColumnarObservationSeries from an empty sequence")
        vals = []
        ts_ns = []
        inferred_unit = unit
        inferred_ccy = None
        inferred_ref = None
        for item in seq:
            raw_val = getattr(item, "value", None)
            if hasattr(raw_val, "value"):
                v_unit = getattr(raw_val, "unit", None)
                v_ccy = getattr(raw_val, "currency", None)
                raw_val = raw_val.value
            else:
                v_unit = getattr(item, "unit", None)
                v_ccy = getattr(item, "currency", None)
            if inferred_unit is None and v_unit is not None:
                inferred_unit = v_unit
            if inferred_ccy is None and v_ccy is not None:
                inferred_ccy = v_ccy
            if inferred_ref is None:
                ref = getattr(item, "observable_id", None) or getattr(item, "observable_reference", None)
                if ref is not None:
                    inferred_ref = str(ref)
            if v_unit is not None and inferred_unit is not None and v_unit != inferred_unit:
                raise InvalidObservationValueError(f"Mismatched unit {v_unit!r} (expected {inferred_unit!r})")
            vals.append(raw_val)
            ts = getattr(item, "timestamp", None) or getattr(item, "available_at", None) or getattr(item, "observed_at", None)
            if ts is not None:
                ts_ns.append(int(ts.timestamp() * 1_000_000_000))
        if inferred_unit is None:
            raise InvalidObservationValueError("A common unit is required")
        return cls(
            vals,
            unit=inferred_unit,
            currency=inferred_ccy,
            observable_reference=inferred_ref,
            timestamps_ns=ts_ns if len(ts_ns) == len(vals) else None,
        )

    @classmethod
    def from_pandas(cls, frame: Any, *, unit: str, value_column: str = "value", weight_column: str | None = None) -> ColumnarObservationSeries:
        """Lazily extract dense columns from a pandas DataFrame without importing pandas at module load."""
        vals = frame[value_column].tolist()
        weights = frame[weight_column].tolist() if weight_column is not None else None
        return cls(vals, unit=unit, weights=weights)

    @classmethod
    def from_arrow(cls, table: Any, *, unit: str, value_column: str = "value", weight_column: str | None = None) -> ColumnarObservationSeries:
        """Lazily extract dense columns from a PyArrow Table without importing pyarrow at module load."""
        val_col = table.column(value_column)
        if val_col.null_count:
            raise MissingObservationError(f"Missing {value_column}")
        weights = None
        if weight_column is not None:
            w_col = table.column(weight_column)
            if w_col.null_count:
                raise MissingObservationError(f"Missing {weight_column}")
            weights = w_col.to_pylist()
        return cls(val_col.to_pylist(), unit=unit, weights=weights)

    @classmethod
    def from_parquet(cls, path: Any, *, unit: str, value_column: str = "value", weight_column: str | None = None) -> ColumnarObservationSeries:
        """Lazily read selected columns from a Parquet file/buffer."""
        from pyarrow.parquet import read_table

        cols = [value_column] + ([weight_column] if weight_column is not None else [])
        return cls.from_arrow(read_table(path, columns=cols), unit=unit, value_column=value_column, weight_column=weight_column)

    def to_numpy(self) -> "ndarray":
        """Expose a zero-copy read-only NumPy float64 view (imports numpy lazily)."""
        import numpy as np

        return np.frombuffer(self._values_bytes, dtype=np.float64)

    def to_numeric_path(self) -> NumericPath:
        """Convert to a NumPy-backed :class:`NumericPath` (imports numpy lazily)."""
        import numpy as np

        w = None if self._weights_bytes is None else np.frombuffer(self._weights_bytes, dtype=np.float64)
        return NumericPath(np.frombuffer(self._values_bytes, dtype=np.float64), unit=self.unit, weights=w)

    def extrema(self) -> tuple[float, float]:
        vals = self.values
        return float(min(vals)), float(max(vals))

    def mean(self) -> float:
        """Overflow-safe scaled arithmetic or weighted mean using compensated summation (math.fsum)."""
        vals = self.values
        low, high = self.extrema()
        if low == high:
            return low
        scale = max(abs(low), abs(high))
        if self._weights_bytes is None:
            ratio = math.fsum(v / scale for v in vals) / self._length
        else:
            ws = self.weights
            assert ws is not None
            w_scale = max(ws)
            num = math.fsum((v / scale) * (w / w_scale) for v, w in zip(vals, ws))
            den = math.fsum(w / w_scale for w in ws)
            ratio = num / den
        clamped = max(-1.0, min(1.0, ratio))
        return float(clamped * scale)

    def scale(self, factor: float | int) -> ColumnarObservationSeries:
        """Multiply every element by a finite scalar ``factor``."""
        f = float(factor)
        if not math.isfinite(f):
            raise InvalidObservationValueError("Scale factor must be finite")
        return ColumnarObservationSeries(
            (v * f for v in self.values),
            unit=self.unit,
            weights=self.weights,
            currency=self.currency,
            observable_reference=self.observable_reference,
        )

    def shift(self, offset: float | int) -> ColumnarObservationSeries:
        """Add a finite scalar ``offset`` to every element."""
        o = float(offset)
        if not math.isfinite(o):
            raise InvalidObservationValueError("Shift offset must be finite")
        return ColumnarObservationSeries(
            (v + o for v in self.values),
            unit=self.unit,
            weights=self.weights,
            currency=self.currency,
            observable_reference=self.observable_reference,
        )

    def cumulative_sum(self) -> ColumnarObservationSeries:
        """Compute running cumulative sum using compensated accumulation."""
        out: list[float] = []
        running = 0.0
        comp = 0.0
        for v in self.values:
            y = v - comp
            t = running + y
            comp = (t - running) - y
            running = t
            out.append(running)
        return ColumnarObservationSeries(
            out,
            unit=self.unit,
            currency=self.currency,
            observable_reference=self.observable_reference,
        )

    def simple_returns(self) -> ColumnarObservationSeries:
        """Compute period simple returns ``(P_t / P_{t-1}) - 1``, rejecting zero denominators."""
        vals = self.values
        if len(vals) < 2:
            raise InvalidObservationValueError("At least two observations are required for returns")
        out: list[float] = []
        for prev, curr in zip(vals, vals[1:]):
            if prev == 0.0:
                raise InvalidObservationValueError("Simple return undefined when prior price is zero")
            out.append((curr / prev) - 1.0)
        return ColumnarObservationSeries(out, unit="1", observable_reference=self.observable_reference)

    def log_returns(self) -> ColumnarObservationSeries:
        """Compute period log returns ``ln(P_t / P_{t-1})``, rejecting non-positive prices."""
        vals = self.values
        if len(vals) < 2:
            raise InvalidObservationValueError("At least two observations are required for log returns")
        if min(vals) <= 0.0:
            raise InvalidObservationValueError("Log return requires strictly positive prices")
        return ColumnarObservationSeries(
            (math.log(curr / prev) for prev, curr in zip(vals, vals[1:])),
            unit="1",
            observable_reference=self.observable_reference,
        )


@dataclass(frozen=True, slots=True, eq=False, init=False)
class NumericPath:
    """Dense NumPy-backed analysis input. An explicit weight vector is optional."""

    values: "ndarray"
    unit: str
    weights: "ndarray | None"

    def __init__(self, values, *, unit, weights=None):
        if not isinstance(unit, str) or not unit.strip():
            raise InvalidObservationValueError("A common unit is required")
        column = _column(values, "values")
        if weights is not None:
            weights = _column(weights, "weights")
            if weights.shape != column.shape or weights.min() < 0 or weights.max() == 0:
                raise InvalidObservationValueError("Expected aligned nonnegative weights with positive total")
        object.__setattr__(self, "values", column)
        object.__setattr__(self, "weights", weights)
        object.__setattr__(self, "unit", unit.strip())

    @classmethod
    def from_arrow(cls, table, *, unit, value_column="value", weight_column=None):
        """Extract native integer or floating columns without materialising Python rows."""
        def read(name):
            column = table.column(name)
            if column.null_count:
                raise MissingObservationError(f"Missing {name}")
            return column.to_numpy(zero_copy_only=False)

        return cls(read(value_column), unit=unit,
                   weights=read(weight_column) if weight_column is not None else None)

    def extrema(self) -> tuple[float, float]:
        return float(self.values.min()), float(self.values.max())

    def mean(self) -> float:
        """Scale before reduction to avoid overflow for large finite inputs."""
        import numpy as np

        low, high = self.extrema()
        if low == high:
            return low
        scale = max(abs(low), abs(high))
        weights = None if self.weights is None else self.weights / self.weights.max()
        ratio = np.average(self.values / scale, weights=weights)
        return float(np.clip(ratio, -1, 1) * scale)

    def scale(self, factor: float) -> NumericPath:
        if not math.isfinite(float(factor)):
            raise InvalidObservationValueError("Scale factor must be finite")
        return NumericPath(self.values * float(factor), unit=self.unit, weights=self.weights)

    def cumulative_sum(self) -> NumericPath:
        import numpy as np

        return NumericPath(np.cumsum(self.values), unit=self.unit)

    def log_returns(self) -> NumericPath:
        import numpy as np

        if self.values.size < 2:
            raise InvalidObservationValueError("At least two observations are required for log returns")
        if float(self.values.min()) <= 0.0:
            raise InvalidObservationValueError("Log return requires strictly positive prices")
        return NumericPath(np.log(self.values[1:] / self.values[:-1]), unit="1")
