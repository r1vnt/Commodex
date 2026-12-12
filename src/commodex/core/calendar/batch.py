"""Ordered, shape-preserving calendar batches using the scalar calculation engines.

Eager calls return the input container's shape (object dtype preserves exact
calendar values). ``error_policy='collect'`` returns BatchResult with positional
errors. ``raise`` publishes no partial result; ``mask`` substitutes None.
Streaming iter_batches is atomic per chunk, not across previously yielded chunks.
Parallelism is opt-in, bounded by chunk_size, and requires thread-safe providers.
No optional data library is imported for ordinary Python inputs.
"""

from __future__ import annotations

import importlib
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from itertools import islice, zip_longest
from math import isnan, prod
from threading import RLock

from .enums import EndOfMonthPolicy
from .exceptions import BatchCalculationError, BatchInputError
from .policies import BatchErrorPolicy


@dataclass(frozen=True, slots=True)
class Scalar:
    """Mark an iterable (e.g. an interval set or record collection) as one input."""

    value: object


@dataclass(frozen=True, slots=True)
class BatchIssue:
    index: int
    position: tuple[int, ...]
    label: object
    error: Exception


@dataclass(frozen=True, slots=True)
class BatchResult:
    values: object
    errors: tuple[BatchIssue, ...]
    missing: tuple[int, ...]
    shape: tuple[int, ...]

    @property
    def successful(self):
        return not self.errors


def _python_shape(value):
    if not isinstance(value, (list, tuple)):
        return (), [value]
    if not value:
        return (0,), []
    if not any(isinstance(item, (list, tuple)) for item in value):
        return (len(value),), list(value)
    children = [_python_shape(item) for item in value]
    shape = children[0][0]
    if any(child[0] != shape for child in children):
        raise BatchInputError(
            "Nested batch inputs must be rectangular; wrap iterable scalar values in Scalar."
        )
    return (len(value), *shape), [item for _, items in children for item in items]


class _Column:
    def __init__(self, value):
        self.original, self.kind, self.labels = value, "scalar", None
        if isinstance(value, Scalar):
            self.shape, self.values = (), [value]
            return
        module = type(value).__module__.split(".")[0]
        self.module = module
        if module == "numpy" and hasattr(value, "shape"):
            self.kind, self.shape = "numpy", tuple(value.shape)
            self.values = list(value.flat) if self.shape else [value[()]]
        elif module == "pandas":
            pd = importlib.import_module("pandas")
            if isinstance(value, pd.DataFrame):
                self.kind, self.shape, self.values = (
                    "dataframe",
                    value.shape,
                    list(value.to_numpy(dtype=object).flat),
                )
                self.labels = (value.index, value.columns)
            elif isinstance(value, (pd.Series, pd.Index)):
                self.kind = "series" if isinstance(value, pd.Series) else "index"
                self.shape, self.values = (len(value),), list(value)
                self.labels = (value.index,) if self.kind == "series" else None
            else:
                self.shape, self.values = (), [value]
        elif module == "pyarrow" and hasattr(value, "to_pylist"):
            self.kind, self.values = "arrow", value.to_pylist()
            if any(isinstance(item, dict) for item in self.values):
                raise BatchInputError("Arrow tables require selecting an array column.")
            self.shape = (len(self.values),)
        elif module == "polars" and hasattr(value, "to_list"):
            self.kind, self.values = "polars", value.to_list()
            self.shape = (len(self.values),)
        elif module == "polars" and hasattr(value, "rows"):
            self.kind, self.shape = "polars_frame", value.shape
            self.values = [item for row in value.rows() for item in row]
        elif module == "xarray" and hasattr(value, "dims"):
            if not hasattr(value, "shape"):
                raise BatchInputError("Select a DataArray from an xarray Dataset.")
            self.kind, self.shape, self.values = (
                "xarray",
                value.shape,
                list(value.values.flat),
            )
            self.labels = tuple(value.get_index(dimension) for dimension in value.dims)
        elif isinstance(value, (list, tuple)):
            self.kind = "tuple" if isinstance(value, tuple) else "list"
            self.shape, self.values = _python_shape(value)
        elif isinstance(value, Iterable) and not isinstance(
            value, (str, bytes, Mapping)
        ):
            self.kind, self.values = "list", list(value)
            self.shape = (len(self.values),)
        else:
            self.shape, self.values = (), [value]

    def label(self, position):
        if self.labels is None:
            return position
        return tuple(axis[index] for axis, index in zip(self.labels, position))

    def restore(self, values, shape):
        if not shape:
            return values[0]
        if self.kind in {"numpy", "series", "dataframe", "index", "xarray"}:
            np = importlib.import_module("numpy")
            array = np.empty(len(values), dtype=object)
            # Slice assignment expands tuple-valued cells; assign individual objects.
            for index, value in enumerate(values):
                array[index] = value
            array = array.reshape(shape)
            if self.kind == "numpy":
                return array
            if self.kind == "xarray":
                return self.original.copy(data=array)
            pd = importlib.import_module("pandas")
            if self.kind == "series":
                return pd.Series(
                    array,
                    index=self.original.index,
                    name=self.original.name,
                    dtype=object,
                )
            if self.kind == "dataframe":
                return pd.DataFrame(
                    array,
                    index=self.original.index,
                    columns=self.original.columns,
                    dtype=object,
                )
            return pd.Index(
                array, name=self.original.name, dtype=object, tupleize_cols=False
            )
        if self.kind == "arrow":
            pa = importlib.import_module("pyarrow")
            zones = {
                getattr(value.tzinfo, "key", str(value.tzinfo))
                for value in values
                if isinstance(value, datetime)
            }
            if len(zones) > 1:
                raise BatchInputError(
                    "One Arrow timestamp column cannot preserve mixed timezone identities; select output='python'."
                )
            try:
                return pa.array(values)
            except (TypeError, ValueError, pa.ArrowException) as error:
                raise BatchInputError(
                    "Result has no lossless Arrow representation; select output='python'.",
                    cause=error,
                ) from error
        if self.kind in {"polars", "polars_frame"}:
            pl = importlib.import_module("polars")
            if self.kind == "polars":
                return pl.Series(self.original.name, values, dtype=pl.Object)
            columns = {
                name: pl.Series(name, values[index :: shape[1]], dtype=pl.Object)
                for index, name in enumerate(self.original.columns)
            }
            return pl.DataFrame(columns)
        return _nested(values, shape, self.kind == "tuple")


def _nested(values, shape, tuples=False):
    if len(shape) == 1:
        return tuple(values) if tuples else list(values)
    step = prod(shape[1:])
    rows = [
        _nested(values[index * step : (index + 1) * step], shape[1:], tuples)
        for index in range(shape[0])
    ]
    return tuple(rows) if tuples else rows


def _broadcast(columns):
    rank = max((len(column.shape) for column in columns), default=0)
    result = []
    for axis in range(rank):
        sizes = {
            ((1,) * (rank - len(column.shape)) + column.shape)[axis]
            for column in columns
        } - {1}
        if len(sizes) > 1:
            raise BatchInputError("Input shapes cannot be broadcast.")
        result.append(next(iter(sizes), 1))
    return tuple(result)


def _position(index, shape):
    result = []
    for size in reversed(shape):
        index, item = divmod(index, size)
        result.append(item)
    return tuple(reversed(result))


def _cell(column, position):
    if not column.shape:
        return column.values[0]
    index = 0
    for size, item in zip(column.shape, position[-len(column.shape) :]):
        index = index * size + (0 if size == 1 else item)
    return column.values[index]


def _missing(value):
    if value is None or type(value) is float and isnan(value):
        return True
    module = type(value).__module__.split(".")[0]
    if module == "pandas":
        return type(value).__name__ in {"NaTType", "NAType"}
    if module == "numpy":
        np = importlib.import_module("numpy")
        return (
            bool(np.isnat(value))
            if isinstance(value, (np.datetime64, np.timedelta64))
            else isinstance(value, np.floating) and bool(np.isnan(value))
        )
    return False


def _native(value):
    if isinstance(value, Scalar):
        return value.value
    module = type(value).__module__.split(".")[0]
    if module == "pandas" and hasattr(value, "to_pydatetime"):
        if value.nanosecond:
            raise BatchInputError(
                "Nanosecond timestamps cannot be silently rounded to microseconds."
            )
        return value.to_pydatetime()
    if module == "numpy":
        np = importlib.import_module("numpy")
        if isinstance(value, np.datetime64):
            unit = np.datetime_data(value.dtype)[0]
            if unit in {"Y", "M", "W", "D"}:
                return value.astype("datetime64[D]").item()
            exact = value.astype("datetime64[us]")
            if exact.astype(value.dtype) != value:
                raise BatchInputError(
                    "Timestamp precision exceeds the scalar microsecond model."
                )
            result = exact.item()
            if type(result) is not datetime:
                raise BatchInputError(
                    "Timestamp is outside the scalar datetime domain."
                )
            return result
        if isinstance(value, np.generic):
            return value.item()
    return value


def _options(error_policy, missing, chunk_size, workers, output):
    policy = (
        error_policy.action
        if isinstance(error_policy, BatchErrorPolicy)
        else error_policy
    )
    if policy not in {"raise", "collect", "mask"} or missing not in {
        "raise",
        "propagate",
    }:
        raise BatchInputError(
            "Use raise/collect/mask errors and raise/propagate missing values."
        )
    if type(chunk_size) is not int or not 1 <= chunk_size <= 1_000_000:
        raise BatchInputError("chunk_size must lie in 1..1000000.")
    if (
        type(workers) is not int
        or not 1 <= workers <= 64
        or output not in {"preserve", "python"}
    ):
        raise BatchInputError(
            "workers must lie in 1..64; output is preserve or python."
        )
    return policy


def batch_map(
    function,
    *inputs,
    error_policy="raise",
    missing="raise",
    chunk_size=4096,
    workers=1,
    output="preserve",
    return_result=False,
):
    """Broadcast explicit columns; labelled inputs must match rather than realign.

    Object outputs intentionally retain date/datetime distinctions, Decimal,
    timedelta, provenance and UTC wrappers without lossy dtype inference.
    Missing values propagate only when explicitly requested.
    """
    policy = _options(error_policy, missing, chunk_size, workers, output)
    if not callable(function) or not inputs:
        raise BatchInputError("Supply a scalar function and at least one input.")
    columns = [_Column(value) for value in inputs]
    shape = _broadcast(columns)
    owners = [column for column in columns if column.shape == shape and column.shape]
    owner = next(
        (column for column in owners if column.labels is not None),
        owners[0] if owners else columns[0],
    )
    if output == "preserve" and not owners and shape:
        numpy_owner = next(
            (column for column in columns if column.kind == "numpy"), None
        )
        owner = (
            numpy_owner if numpy_owner is not None else _Column([])
        )  # Expanded shapes have no original index to invent.
    for column in columns:
        if (
            column.kind == owner.kind == "xarray"
            and column.original.dims != owner.original.dims
        ):
            raise BatchInputError(
                "xarray batch dimensions must match in order and name."
            )
        if (
            column.kind == owner.kind == "polars_frame"
            and column.original.columns != owner.original.columns
        ):
            raise BatchInputError("Polars frame columns must match in order and name.")
        if column.labels is not None and (
            column.shape != shape
            or owner.labels is None
            or len(column.labels) != len(owner.labels)
            or any(not a.equals(b) for a, b in zip(column.labels, owner.labels))
        ):
            raise BatchInputError(
                "Labelled inputs must have identical indexes/columns and output shape."
            )
    values, errors, absent = [], [], []

    def calculate(index):
        position = _position(index, shape)
        try:
            raw = tuple(_cell(column, position) for column in columns)
            if any(_missing(value) for value in raw):
                if missing == "propagate":
                    return None, None, True
                raise BatchInputError(
                    "Missing batch input requires missing='propagate'."
                )
            return function(*(_native(value) for value in raw)), None, False
        except Exception as error:  # noqa: BLE001 -- the batch policy retains each arbitrary callback exception for the caller.
            return (
                None,
                BatchIssue(index, position, owner.label(position), error),
                False,
            )

    pool = None if workers == 1 else ThreadPoolExecutor(max_workers=workers)
    try:
        for start in range(0, prod(shape), chunk_size):
            indices = range(start, min(start + chunk_size, prod(shape)))
            calculated = (
                map(calculate, indices)
                if pool is None
                else pool.map(calculate, indices)
            )
            for index, (value, issue, is_missing) in zip(indices, calculated):
                if issue is not None:
                    if policy == "raise":
                        raise BatchCalculationError(
                            "Calendar batch failed; no partial result was returned.",
                            cause=issue.error,
                            details={
                                "index": index,
                                "position": issue.position,
                                "label": issue.label,
                            },
                        ) from issue.error
                    errors.append(issue)
                if is_missing:
                    absent.append(index)
                values.append(value)
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    restored = (
        _nested(values, shape)
        if output == "python" and shape
        else owner.restore(values, shape)
    )
    result = BatchResult(restored, tuple(errors), tuple(absent), shape)
    return result if return_result or policy == "collect" else result.values


def iter_batches(function, *inputs, chunk_size=4096, **options):
    """Stream one-dimensional iterables in bounded chunks, broadcasting scalars.

    Scalars or Scalar(value) broadcast. Iterable lengths must match; generators
    are never materialised in full. A length mismatch can follow yielded chunks.
    Error indices in each BatchResult are global stream positions.
    """
    _options(
        options.get("error_policy", "raise"),
        options.get("missing", "raise"),
        chunk_size,
        options.get("workers", 1),
        "python",
    )
    iterable = lambda value: (
        not isinstance(value, (Scalar, str, bytes, Mapping))
        and isinstance(value, Iterable)
    )
    streams = [iter(value) for value in inputs if iterable(value)]
    if not streams:
        raise BatchInputError("Streaming requires at least one iterable column.")
    sentinel, offset = object(), 0
    rows = zip_longest(*streams, fillvalue=sentinel)
    while chunk := tuple(islice(rows, chunk_size)):
        if any(any(cell is sentinel for cell in row) for row in chunk):
            raise BatchInputError("Streaming input lengths differ.")
        stream_index, columns = 0, []
        for value in inputs:
            if iterable(value):
                columns.append(
                    [
                        Scalar(row[stream_index])
                        if isinstance(row[stream_index], (tuple, list))
                        else row[stream_index]
                        for row in chunk
                    ]
                )
                stream_index += 1
            else:
                columns.append(value)
        # Internal records are treated as scalar cells, including interval sets.
        local_options = {**options, "output": "python", "return_result": True}
        try:
            result = batch_map(
                function, *columns, chunk_size=chunk_size, **local_options
            )
        except BatchCalculationError as error:
            index = offset + error.details["index"]
            raise BatchCalculationError(
                "Streaming calendar chunk failed; earlier chunks may have been yielded.",
                cause=error.underlying_exception,
                details={"index": index, "position": (index,), "label": (index,)},
            ) from error
        yield BatchResult(
            result.values,
            tuple(
                BatchIssue(
                    issue.index + offset,
                    (issue.index + offset,),
                    (issue.index + offset,),
                    issue.error,
                )
                for issue in result.errors
            ),
            tuple(index + offset for index in result.missing),
            (len(chunk),),
        )
        offset += len(chunk)


def _opt_col(value):
    return Scalar(None) if value is None else value


def _snapshot_registry(registry):
    if registry is None:
        return None
    from .registry import CalendarRegistry

    if not isinstance(registry, CalendarRegistry):
        raise BatchInputError("registry must be a CalendarRegistry instance.")
    return registry.snapshot()


def _merge_context(options, *, registry=None, as_of=None, version=None):
    merged = dict(options) if options else {}
    if registry is not None:
        merged["registry"] = registry
    if as_of is not None:
        merged["as_of"] = as_of
    if version is not None:
        merged["version"] = version
    return merged


# ---------------------------------------------------------------------------
# 1–3. Day Classification Batches
# ---------------------------------------------------------------------------


def is_business_day_batch(
    dates,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    indexes=None,
    options=None,
    **batch,
):
    if indexes is not None:
        if (
            calendars is not None
            or as_of is not None
            or versions is not None
            or registry is not None
            or options
        ):
            raise BatchInputError(
                "Supply calendars/historical options or pinned business-day indexes, not both."
            )
        from .cache import BusinessDayIndex
        from .date_index import BusinessDayIndex as IndexedCalendar

        def indexed(day, index):
            if (
                not isinstance(index, (BusinessDayIndex, IndexedCalendar))
                or isinstance(index, IndexedCalendar)
                and index.kind != "business"
            ):
                raise BatchInputError("Expected a pinned BusinessDayIndex.")
            return index.contains(day)

        return batch_map(indexed, dates, indexes, **batch)

    if as_of is None and versions is None and registry is None and not options:
        from .business_days import _Engine, is_business_day
        from .historical import HistoricalCalendar
        from .versioning import CalendarVersionHistory

        engines, lock = {}, RLock()

        def fast_calculate(day, calendar):
            if isinstance(calendar, (str, CalendarVersionHistory, HistoricalCalendar)):
                return is_business_day(day, calendar)
            identity = id(calendar)
            with lock:
                if identity not in engines:
                    engines[identity] = _Engine(calendar)
            return engines[identity].eligible(day)

        return batch_map(fast_calculate, dates, _opt_col(calendars), **batch)

    from .business_days import is_business_day

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, calendar, cutoff, ver: is_business_day(
            day,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def is_trading_day_batch(
    dates,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    indexes=None,
    options=None,
    **batch,
):
    if indexes is not None:
        if (
            calendars is not None
            or as_of is not None
            or versions is not None
            or registry is not None
            or options
        ):
            raise BatchInputError(
                "Supply calendars/historical options or pinned trading-day indexes, not both."
            )
        from .date_index import BusinessDayIndex as IndexedCalendar
        from .trading_days import TradingDayIndex

        def indexed(day, index):
            if isinstance(index, TradingDayIndex):
                return index.contains(day)
            if isinstance(index, IndexedCalendar) and index.kind == "trading":
                return index.is_business_day(day)
            raise BatchInputError("Expected a pinned TradingDayIndex.")

        return batch_map(indexed, dates, indexes, **batch)

    from .trading_days import is_trading_day

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, calendar, cutoff, ver: is_trading_day(
            day,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def is_calendar_day_batch(dates, *, minimum=None, maximum=None, **batch):
    from .calendar_days import MAX_CIVIL_DATE, MIN_CIVIL_DATE, validate_civil_date

    lo = MIN_CIVIL_DATE if minimum is None else minimum
    hi = MAX_CIVIL_DATE if maximum is None else maximum
    return batch_map(
        lambda day: validate_civil_date(day, minimum=lo, maximum=hi) == day,
        dates,
        **batch,
    )


# ---------------------------------------------------------------------------
# 4–8. Calendar, Business & Trading Day Offset Batches
# ---------------------------------------------------------------------------


def add_calendar_days_batch(dates, offsets, *, overflow="raise", **batch):
    from .calendar_days import add_days

    return batch_map(
        lambda day, offset: add_days(day, offset, overflow=overflow),
        dates,
        offsets,
        **batch,
    )


def add_calendar_months_batch(
    dates, offsets, *, end_of_month=EndOfMonthPolicy.CLAMP, overflow="raise", **batch
):
    from .calendar_days import add_months

    return batch_map(
        lambda day, offset, eom: add_months(
            day, offset, end_of_month=eom, overflow=overflow
        ),
        dates,
        offsets,
        end_of_month,
        **batch,
    )


def add_calendar_years_batch(
    dates,
    offsets,
    *,
    leap_day_policy=None,
    end_of_month=None,
    overflow="raise",
    **batch,
):
    from .calendar_days import add_years

    return batch_map(
        lambda day, offset, ldp, eom: add_years(
            day, offset, leap_day_policy=ldp, end_of_month=eom, overflow=overflow
        ),
        dates,
        offsets,
        _opt_col(leap_day_policy),
        _opt_col(end_of_month),
        **batch,
    )


def add_business_days_batch(
    dates,
    offsets,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .business_days import add_business_days

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, offset, calendar, cutoff, ver: add_business_days(
            day,
            offset,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        offsets,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def add_trading_days_batch(
    dates,
    offsets,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .trading_days import add_trading_days

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, offset, calendar, cutoff, ver: add_trading_days(
            day,
            offset,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        offsets,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


# ---------------------------------------------------------------------------
# 9. Date Adjustment Batches
# ---------------------------------------------------------------------------


def adjust_dates_batch(
    dates,
    conventions="following",
    calendars=None,
    *,
    eligibility="business",
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .adjustments import adjust_date

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, convention, calendar, cutoff, ver: adjust_date(
            day,
            convention,
            calendar=calendar,
            eligibility=eligibility,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        conventions,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def adjust_business_days_batch(
    dates,
    conventions="following",
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .business_days import adjust_business_day

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, convention, calendar, cutoff, ver: adjust_business_day(
            day,
            convention,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        conventions,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


# ---------------------------------------------------------------------------
# 10–13. Signed Distance & Counting Batches
# ---------------------------------------------------------------------------


def business_day_distance_batch(
    starts,
    ends,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .business_days import business_day_distance

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda start, end, calendar, cutoff, ver: business_day_distance(
            start,
            end,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        starts,
        ends,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def trading_day_distance_batch(
    starts,
    ends,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .trading_days import trading_day_distance

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda start, end, calendar, cutoff, ver: trading_day_distance(
            start,
            end,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        starts,
        ends,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def count_business_days_batch(
    starts,
    ends,
    calendars=None,
    *,
    include_start=True,
    include_end=False,
    as_of=None,
    versions=None,
    registry=None,
    indexes=None,
    options=None,
    **batch,
):
    if indexes is not None:
        if (
            calendars is not None
            or as_of is not None
            or versions is not None
            or registry is not None
            or options
            or not include_start
            or include_end
        ):
            raise BatchInputError(
                "Pinned index counting uses half-open ranges without additional calendar options."
            )
        from .cache import BusinessDayIndex
        from .date_index import BusinessDayIndex as IndexedCalendar

        def indexed(start, end, index):
            if (
                not isinstance(index, (BusinessDayIndex, IndexedCalendar))
                or isinstance(index, IndexedCalendar)
                and index.kind != "business"
            ):
                raise BatchInputError("Expected a pinned BusinessDayIndex.")
            return index.count(start, end)

        return batch_map(indexed, starts, ends, indexes, **batch)

    from .counting import count_business_days

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda start, end, calendar, cutoff, ver: count_business_days(
            start,
            end,
            calendar=calendar,
            include_start=include_start,
            include_end=include_end,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        starts,
        ends,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def count_trading_days_batch(
    starts,
    ends,
    calendars=None,
    *,
    include_start=True,
    include_end=False,
    as_of=None,
    versions=None,
    registry=None,
    indexes=None,
    options=None,
    **batch,
):
    if indexes is not None:
        if (
            calendars is not None
            or as_of is not None
            or versions is not None
            or registry is not None
            or options
            or not include_start
            or include_end
        ):
            raise BatchInputError(
                "Pinned index counting uses half-open ranges without additional calendar options."
            )
        from .date_index import BusinessDayIndex as IndexedCalendar
        from .trading_days import TradingDayIndex

        def indexed(start, end, index):
            if isinstance(index, TradingDayIndex):
                return index.count(start, end)
            if isinstance(index, IndexedCalendar) and index.kind == "trading":
                return index.count(start, end)
            raise BatchInputError("Expected a pinned TradingDayIndex.")

        return batch_map(indexed, starts, ends, indexes, **batch)

    from .counting import count_trading_days

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda start, end, calendar, cutoff, ver: count_trading_days(
            start,
            end,
            calendar=calendar,
            include_start=include_start,
            include_end=include_end,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        starts,
        ends,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def business_days_between_batch(
    starts,
    ends,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    indexes=None,
    **batch,
):
    if indexes is not None:
        if (
            calendars is not None
            or as_of is not None
            or versions is not None
            or registry is not None
            or options
        ):
            raise BatchInputError(
                "Pinned index counting uses half-open ranges without additional calendar options."
            )
        from .cache import BusinessDayIndex
        from .date_index import BusinessDayIndex as IndexedCalendar

        def indexed(start, end, index):
            if (
                not isinstance(index, (BusinessDayIndex, IndexedCalendar))
                or isinstance(index, IndexedCalendar)
                and index.kind != "business"
            ):
                raise BatchInputError("Expected a pinned BusinessDayIndex.")
            return index.count(start, end)

        return batch_map(indexed, starts, ends, indexes, **batch)

    from .business_days import business_days_between

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda start, end, calendar, cutoff, ver: business_days_between(
            start,
            end,
            calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        starts,
        ends,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


# ---------------------------------------------------------------------------
# 14–17. Ordinal & Month-End Batches
# ---------------------------------------------------------------------------


def nth_business_day_batch(
    periods,
    ordinals=1,
    calendars=None,
    *,
    invalid=None,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    reg = _snapshot_registry(registry)
    if invalid is None:
        from .business_days import nth_business_day

        return batch_map(
            lambda period, n, calendar, cutoff, ver: nth_business_day(
                period,
                n,
                calendar,
                **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
            ),
            periods,
            ordinals,
            _opt_col(calendars),
            _opt_col(as_of),
            _opt_col(versions),
            **batch,
        )
    from .ordinals import nth_business_day as ordinal_nth_business_day

    return batch_map(
        lambda period, n, calendar, cutoff, ver: ordinal_nth_business_day(
            period,
            n,
            calendar=calendar,
            invalid=invalid,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        periods,
        ordinals,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def nth_weekday_batch(
    periods, weekdays, ordinals=1, *, invalid="raise", options=None, **batch
):
    from .ordinals import nth_weekday

    return batch_map(
        lambda period, weekday, n: nth_weekday(
            period, weekday, n, invalid=invalid, **(options or {})
        ),
        periods,
        weekdays,
        ordinals,
        **batch,
    )


def month_end_batch(dates, **batch):
    from .calendar_days import end_of_month

    return batch_map(end_of_month, dates, **batch)


def business_month_end_batch(
    dates,
    calendars=None,
    *,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    from .business_days import last_business_day_of_month

    reg = _snapshot_registry(registry)
    return batch_map(
        lambda day, calendar, cutoff, ver: last_business_day_of_month(
            day,
            calendar=calendar,
            **_merge_context(options, registry=reg, as_of=cutoff, version=ver),
        ),
        dates,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


# ---------------------------------------------------------------------------
# 18. Declarative Date Rule Evaluation & Additional Domain Batches
# ---------------------------------------------------------------------------


def evaluate_date_rules_batch(
    anchors,
    rules,
    *,
    contexts=None,
    calendars=None,
    as_of=None,
    versions=None,
    registry=None,
    options=None,
    **batch,
):
    if (
        calendars is None
        and as_of is None
        and versions is None
        and registry is None
        and not options
    ):
        return batch_map(
            lambda anchor, rule, context: rule.evaluate(anchor, context=context),
            anchors,
            rules,
            _opt_col(contexts),
            **batch,
        )
    if contexts is not None:
        raise BatchInputError(
            "Supply RuleContext instances via contexts or calendar/historical selectors, not both."
        )
    from .date_rules import RuleContext, evaluate_rule
    from .historical import HistoricalCalendar, bind_calendar
    from .types import UTCTimestamp
    from .versioning import CalendarVersionHistory

    reg = _snapshot_registry(registry)

    def eval_cell(anchor, rule, calendar, cutoff, ver):
        extra = dict(options) if options else {}
        ts = (
            None
            if cutoff is None
            else (cutoff if isinstance(cutoff, UTCTimestamp) else UTCTimestamp(cutoff))
        )
        resolved_cal = calendar
        if (
            reg is not None
            or ver is not None
            or ts is not None
            or extra
            or isinstance(calendar, (str, CalendarVersionHistory, HistoricalCalendar))
        ) and (calendar is not None or reg is not None):
            resolved_cal = bind_calendar(
                calendar, registry=reg, as_of=ts, version=ver, **extra
            )
        ctx = RuleContext(calendar=resolved_cal, as_of=ts)
        return evaluate_rule(rule, anchor, context=ctx)

    return batch_map(
        eval_cell,
        anchors,
        rules,
        _opt_col(calendars),
        _opt_col(as_of),
        _opt_col(versions),
        **batch,
    )


def get_sessions_batch(dates, calendars, *, options=None, **batch):
    from .sessions import get_session

    return batch_map(
        lambda day, calendar: get_session(calendar, day, **(options or {})),
        dates,
        calendars,
        **batch,
    )


def trade_dates_for_timestamps_batch(timestamps, calendars, *, options=None, **batch):
    from .sessions import trade_date_for_timestamp

    return batch_map(
        lambda stamp, calendar: trade_date_for_timestamp(
            calendar, stamp, **(options or {})
        ),
        timestamps,
        calendars,
        **batch,
    )


def convert_timezones_batch(
    timestamps, timezones, *, source_timezones=None, options=None, **batch
):
    from .timezones import convert_timezone

    return batch_map(
        lambda stamp, zone, source: convert_timezone(
            stamp, zone, source_tz=source, **(options or {})
        ),
        timestamps,
        timezones,
        _opt_col(source_timezones),
        **batch,
    )


def resolve_local_times_batch(timestamps, timezones, *, options=None, **batch):
    from .timezones import localise

    return batch_map(
        lambda stamp, zone: localise(stamp, zone, **(options or {})),
        timestamps,
        timezones,
        **batch,
    )


def get_holidays_batch(dates, calendars, *, options=None, **batch):
    from .holidays import get_holidays

    return batch_map(
        lambda day, calendar: get_holidays(calendar, day, **(options or {})),
        dates,
        calendars,
        **batch,
    )


def elapsed_duration_batch(starts, ends, **batch):
    from .durations import elapsed_duration

    return batch_map(elapsed_duration, starts, ends, **batch)


def delivery_duration_batch(starts, ends, *, calendars=None, options=None, **batch):
    from .durations import delivery_duration

    return batch_map(
        lambda start, end, calendar: delivery_duration(
            start, end, calendar=calendar, **(options or {})
        ),
        starts,
        ends,
        _opt_col(calendars),
        **batch,
    )


def session_duration_batch(sessions, *, options=None, **batch):
    from .sessions import session_duration

    return batch_map(
        lambda session: session_duration(session, **(options or {})), sessions, **batch
    )


def get_calendar_versions_batch(histories, versions, **batch):
    from .versioning import get_version

    return batch_map(_history_mapper(get_version), histories, versions, **batch)


def get_calendar_snapshots_batch(
    histories, as_of, *, effective_dates=None, options=None, **batch
):
    from .versioning import reconstruct_calendar_as_of

    calculate = _history_mapper(
        lambda history, cutoff, day: reconstruct_calendar_as_of(
            history, cutoff, effective_date=day, **(options or {})
        )
    )
    return batch_map(calculate, histories, as_of, _opt_col(effective_dates), **batch)


def encode_months_batch(months, *, case_sensitive=False, **batch):
    from .prompt_codes import encode_month

    return batch_map(
        lambda m: encode_month(m, case_sensitive=case_sensitive), months, **batch
    )


def decode_months_batch(codes, *, case_sensitive=False, **batch):
    from .prompt_codes import decode_month

    return batch_map(
        lambda c: decode_month(c, case_sensitive=case_sensitive), codes, **batch
    )


def parse_prompt_codes_batch(
    codes,
    *,
    profile=None,
    context=None,
    reference_dates=None,
    as_of=None,
    resolve=False,
    return_result=False,
    **batch,
):
    from .prompt_codes import parse_prompt_code

    return batch_map(
        lambda code, prof, ctx, ref, cutoff: parse_prompt_code(
            code,
            profile=prof,
            context=ctx,
            reference_date=ref,
            as_of=cutoff,
            resolve=resolve,
            return_result=return_result,
        ),
        codes,
        _opt_col(profile),
        _opt_col(context),
        _opt_col(reference_dates),
        _opt_col(as_of),
        **batch,
    )


def format_prompt_codes_batch(
    tenors, *, profile=None, style=None, year_digits=2, **batch
):
    from .prompt_codes import format_prompt_code

    return batch_map(
        lambda tenor, prof, st, yd: format_prompt_code(
            tenor, profile=prof, style=st, year_digits=yd
        ),
        tenors,
        _opt_col(profile),
        _opt_col(style),
        _opt_col(year_digits),
        **batch,
    )


def resolve_contract_years_batch(
    year_codes,
    *,
    context=None,
    reference_dates=None,
    policy=None,
    contract_months=None,
    **batch,
):
    from .prompt_codes import resolve_contract_year

    return batch_map(
        lambda yc, ctx, ref, pol, cm: resolve_contract_year(
            yc,
            context=ctx,
            reference_date=ref,
            policy=pol,
            contract_month=cm,
        ),
        year_codes,
        _opt_col(context),
        _opt_col(reference_dates),
        _opt_col(policy),
        _opt_col(contract_months),
        **batch,
    )


def resolve_relative_tenors_batch(
    prompts,
    *,
    profile=None,
    context=None,
    reference_dates=None,
    as_of=None,
    product_id=None,
    calendar=None,
    cycle=None,
    registry=None,
    anchor_type=None,
    **batch,
):
    from .prompt_codes import resolve_prompt_code

    reg_col = Scalar(registry)
    return batch_map(
        lambda p, prof, ctx, ref, cutoff, prod, cal, cyc, reg, anc: resolve_prompt_code(
            p,
            profile=prof,
            context=ctx,
            reference_date=ref,
            as_of=cutoff,
            product_id=prod,
            calendar=cal,
            cycle=cyc,
            registry=reg,
            anchor_type=anc,
        ),
        prompts,
        _opt_col(profile),
        _opt_col(context),
        _opt_col(reference_dates),
        _opt_col(as_of),
        _opt_col(product_id),
        _opt_col(calendar),
        _opt_col(cycle),
        reg_col,
        _opt_col(anchor_type),
        **batch,
    )


def offset_tenors_batch(tenors, steps, **batch):
    from .tenors import offset_tenor

    return batch_map(offset_tenor, tenors, steps, **batch)


def generate_contract_chains_batch(
    cycles,
    reference_dates,
    *,
    as_of=None,
    policy="earliest_eligible",
    as_listings=False,
    **batch,
):
    from .contract_cycles import get_contract_chain

    return batch_map(
        lambda cyc, ref, cutoff, pol: get_contract_chain(
            cyc,
            reference_date=ref,
            as_of=cutoff,
            policy=pol,
            as_listings=as_listings,
        ),
        cycles,
        reference_dates,
        _opt_col(as_of),
        _opt_col(policy),
        **batch,
    )


def validate_contract_listings_batch(
    cycles,
    tenors,
    *,
    reference_dates=None,
    as_of=None,
    require_listed=False,
    **batch,
):
    from .contract_cycles import validate_contract_listing

    return batch_map(
        lambda cyc, tenor, ref, cutoff: validate_contract_listing(
            cyc,
            tenor,
            reference_date=ref,
            as_of=cutoff,
            require_listed=require_listed,
        ),
        cycles,
        tenors,
        _opt_col(reference_dates),
        _opt_col(as_of),
        **batch,
    )


def resolve_lme_prompts_batch(
    reference_dates,
    *,
    prompt_kinds="3M",
    calendar=None,
    registry=None,
    as_of=None,
    product_id=None,
    config=None,
    cycle=None,
    **batch,
):
    from .contract_cycles import (
        resolve_cash_prompt,
        resolve_rolling_prompt,
        resolve_three_month_prompt,
        resolve_tom_prompt,
    )

    reg_col = Scalar(registry)
    cfg_col = Scalar(config)
    cyc_col = Scalar(cycle)

    def _resolve_one(ref, kind, cal, reg, cutoff, prod, cfg, cyc):
        k = str(kind).strip().upper()
        kw = {
            "calendar": cal,
            "registry": reg,
            "as_of": cutoff,
            "product_id": prod,
            "config": cfg,
            "cycle": cyc,
        }
        if k == "CASH":
            return resolve_cash_prompt(ref, **kw)
        if k == "TOM":
            return resolve_tom_prompt(ref, **kw)
        if k == "3M":
            return resolve_three_month_prompt(ref, **kw)
        if k.endswith("M") and k[:-1].isdigit():
            return resolve_rolling_prompt(ref, months=int(k[:-1]), rolling_code=k, **kw)
        return resolve_three_month_prompt(ref, **kw)

    return batch_map(
        _resolve_one,
        reference_dates,
        _opt_col(prompt_kinds),
        _opt_col(calendar),
        reg_col,
        _opt_col(as_of),
        _opt_col(product_id),
        cfg_col,
        cyc_col,
        **batch,
    )


def expand_contract_strips_batch(strips, *, granularity="monthly", **batch):
    from .tenors import expand_tenor

    return batch_map(
        lambda item, gran: expand_tenor(item, granularity=gran),
        strips,
        _opt_col(granularity),
        **batch,
    )


def _history_mapper(function):
    """Reuse immutable selections within one batch, with a bounded local LRU."""
    from .versioning import CalendarVersionHistory

    cache, lock = OrderedDict(), RLock()

    def calculate(history, *parameters):
        if not isinstance(history, CalendarVersionHistory):
            return function(history, *parameters)
        key = (id(history), *parameters)
        with lock:
            if key in cache:
                value = cache.pop(key)
                cache[key] = value
                return value
            value = function(history, *parameters)
            cache[key] = value
            if len(cache) > 1024:
                cache.popitem(last=False)
            return value

    return calculate


__all__ = [
    "BatchIssue",
    "BatchResult",
    "Scalar",
    "add_business_days_batch",
    "add_calendar_days_batch",
    "add_calendar_months_batch",
    "add_calendar_years_batch",
    "add_trading_days_batch",
    # Additional domain batch helpers
    "adjust_business_days_batch",
    "adjust_dates_batch",
    "batch_map",
    "business_day_distance_batch",
    "business_days_between_batch",
    "business_month_end_batch",
    "convert_timezones_batch",
    "count_business_days_batch",
    "count_trading_days_batch",
    "decode_months_batch",
    "delivery_duration_batch",
    "elapsed_duration_batch",
    # Contract tenor, prompt-code, cycle, strip batch functions
    "encode_months_batch",
    "evaluate_date_rules_batch",
    "expand_contract_strips_batch",
    "format_prompt_codes_batch",
    "generate_contract_chains_batch",
    "get_calendar_snapshots_batch",
    "get_calendar_versions_batch",
    "get_holidays_batch",
    "get_sessions_batch",
    # 18 core required batch calculations
    "is_business_day_batch",
    "is_calendar_day_batch",
    "is_trading_day_batch",
    "iter_batches",
    "month_end_batch",
    "nth_business_day_batch",
    "nth_weekday_batch",
    "offset_tenors_batch",
    "parse_prompt_codes_batch",
    "resolve_contract_years_batch",
    "resolve_lme_prompts_batch",
    "resolve_local_times_batch",
    "resolve_relative_tenors_batch",
    "session_duration_batch",
    "trade_dates_for_timestamps_batch",
    "trading_day_distance_batch",
    "validate_contract_listings_batch",
]
