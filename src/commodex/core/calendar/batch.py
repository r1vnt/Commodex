"""Ordered, shape-preserving calendar batches using the scalar calculation engines.

Eager calls return the input container's shape (object dtype preserves exact
calendar values). ``error_policy='collect'`` returns BatchResult with positional
errors. ``raise`` publishes no partial result; ``mask`` substitutes None.
Streaming iter_batches is atomic per chunk, not across previously yielded chunks.
Parallelism is opt-in, bounded by chunk_size, and requires thread-safe providers.
No optional data library is imported for ordinary Python inputs.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
import importlib
from itertools import islice, zip_longest
from math import isnan, prod
from threading import RLock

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
        raise BatchInputError("Nested batch inputs must be rectangular; wrap iterable scalar values in Scalar.")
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
                self.kind, self.shape, self.values = "dataframe", value.shape, list(value.to_numpy(dtype=object).flat)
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
            self.kind, self.shape, self.values = "xarray", value.shape, list(value.values.flat)
            self.labels = tuple(value.get_index(dimension) for dimension in value.dims)
        elif isinstance(value, (list, tuple)):
            self.kind = "tuple" if isinstance(value, tuple) else "list"
            self.shape, self.values = _python_shape(value)
        elif isinstance(value, Iterable) and not isinstance(value, (str, bytes, Mapping)):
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
                return pd.Series(array, index=self.original.index, name=self.original.name, dtype=object)
            if self.kind == "dataframe":
                return pd.DataFrame(array, index=self.original.index, columns=self.original.columns, dtype=object)
            return pd.Index(array, name=self.original.name, dtype=object, tupleize_cols=False)
        if self.kind == "arrow":
            pa = importlib.import_module("pyarrow")
            zones = {getattr(value.tzinfo, "key", str(value.tzinfo)) for value in values if isinstance(value, datetime)}
            if len(zones) > 1:
                raise BatchInputError("One Arrow timestamp column cannot preserve mixed timezone identities; select output='python'.")
            try:
                return pa.array(values)
            except (TypeError, ValueError, pa.ArrowException) as error:
                raise BatchInputError("Result has no lossless Arrow representation; select output='python'.", cause=error) from error
        if self.kind in {"polars", "polars_frame"}:
            pl = importlib.import_module("polars")
            if self.kind == "polars":
                return pl.Series(self.original.name, values, dtype=pl.Object)
            columns = {name: pl.Series(name, values[index::shape[1]], dtype=pl.Object)
                       for index, name in enumerate(self.original.columns)}
            return pl.DataFrame(columns)
        return _nested(values, shape, self.kind == "tuple")


def _nested(values, shape, tuples=False):
    if len(shape) == 1:
        return tuple(values) if tuples else list(values)
    step = prod(shape[1:])
    rows = [_nested(values[index * step:(index + 1) * step], shape[1:], tuples) for index in range(shape[0])]
    return tuple(rows) if tuples else rows


def _broadcast(columns):
    rank = max((len(column.shape) for column in columns), default=0)
    result = []
    for axis in range(rank):
        sizes = {((1,) * (rank - len(column.shape)) + column.shape)[axis] for column in columns} - {1}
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
    for size, item in zip(column.shape, position[-len(column.shape):]):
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
        return bool(np.isnat(value)) if isinstance(value, (np.datetime64, np.timedelta64)) else isinstance(value, np.floating) and bool(np.isnan(value))
    return False


def _native(value):
    if isinstance(value, Scalar):
        return value.value
    module = type(value).__module__.split(".")[0]
    if module == "pandas" and hasattr(value, "to_pydatetime"):
        if value.nanosecond:
            raise BatchInputError("Nanosecond timestamps cannot be silently rounded to microseconds.")
        return value.to_pydatetime()
    if module == "numpy":
        np = importlib.import_module("numpy")
        if isinstance(value, np.datetime64):
            unit = np.datetime_data(value.dtype)[0]
            if unit in {"Y", "M", "W", "D"}:
                return value.astype("datetime64[D]").item()
            exact = value.astype("datetime64[us]")
            if exact.astype(value.dtype) != value:
                raise BatchInputError("Timestamp precision exceeds the scalar microsecond model.")
            result = exact.item()
            if type(result) is not datetime:
                raise BatchInputError("Timestamp is outside the scalar datetime domain.")
            return result
        if isinstance(value, np.generic):
            return value.item()
    return value


def _options(error_policy, missing, chunk_size, workers, output):
    policy = error_policy.action if isinstance(error_policy, BatchErrorPolicy) else error_policy
    if policy not in {"raise", "collect", "mask"} or missing not in {"raise", "propagate"}:
        raise BatchInputError("Use raise/collect/mask errors and raise/propagate missing values.")
    if type(chunk_size) is not int or not 1 <= chunk_size <= 1_000_000:
        raise BatchInputError("chunk_size must lie in 1..1000000.")
    if type(workers) is not int or not 1 <= workers <= 64 or output not in {"preserve", "python"}:
        raise BatchInputError("workers must lie in 1..64; output is preserve or python.")
    return policy


def batch_map(function, *inputs, error_policy="raise", missing="raise", chunk_size=4096,
              workers=1, output="preserve", return_result=False):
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
    owner = next((column for column in owners if column.labels is not None), owners[0] if owners else columns[0])
    if output == "preserve" and not owners and shape:
        owner = _Column([])  # Expanded shapes have no original index to invent.
    for column in columns:
        if column.kind == owner.kind == "xarray" and column.original.dims != owner.original.dims:
            raise BatchInputError("xarray batch dimensions must match in order and name.")
        if column.kind == owner.kind == "polars_frame" and column.original.columns != owner.original.columns:
            raise BatchInputError("Polars frame columns must match in order and name.")
        if column.labels is not None:
            if column.shape != shape or owner.labels is None or len(column.labels) != len(owner.labels) or any(
                    not a.equals(b) for a, b in zip(column.labels, owner.labels)):
                raise BatchInputError("Labelled inputs must have identical indexes/columns and output shape.")
    values, errors, absent = [], [], []
    def calculate(index):
        position = _position(index, shape)
        try:
            raw = tuple(_cell(column, position) for column in columns)
            if any(_missing(value) for value in raw):
                if missing == "propagate":
                    return None, None, True
                raise BatchInputError("Missing batch input requires missing='propagate'.")
            return function(*(_native(value) for value in raw)), None, False
        except Exception as error:
            return None, BatchIssue(index, position, owner.label(position), error), False
    pool = None if workers == 1 else ThreadPoolExecutor(max_workers=workers)
    try:
        for start in range(0, prod(shape), chunk_size):
            indices = range(start, min(start + chunk_size, prod(shape)))
            calculated = map(calculate, indices) if pool is None else pool.map(calculate, indices)
            for index, (value, issue, is_missing) in zip(indices, calculated):
                if issue is not None:
                    if policy == "raise":
                        raise BatchCalculationError("Calendar batch failed; no partial result was returned.",
                            cause=issue.error, details={"index": index, "position": issue.position, "label": issue.label}) from issue.error
                    errors.append(issue)
                if is_missing:
                    absent.append(index)
                values.append(value)
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    restored = _nested(values, shape) if output == "python" and shape else owner.restore(values, shape)
    result = BatchResult(restored, tuple(errors), tuple(absent), shape)
    return result if return_result or policy == "collect" else result.values


def iter_batches(function, *inputs, chunk_size=4096, **options):
    """Stream one-dimensional iterables in bounded chunks, broadcasting scalars.

    Scalars or Scalar(value) broadcast. Iterable lengths must match; generators
    are never materialised in full. A length mismatch can follow yielded chunks.
    Error indices in each BatchResult are global stream positions.
    """
    _options(options.get("error_policy", "raise"), options.get("missing", "raise"), chunk_size,
             options.get("workers", 1), "python")
    iterable = lambda value: not isinstance(value, (Scalar, str, bytes, Mapping)) and isinstance(value, Iterable)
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
                columns.append([Scalar(row[stream_index]) if isinstance(row[stream_index], (tuple, list)) else row[stream_index] for row in chunk])
                stream_index += 1
            else:
                columns.append(value)
        # Internal records are treated as scalar cells, including interval sets.
        local_options = {**options, "output": "python", "return_result": True}
        try:
            result = batch_map(function, *columns, chunk_size=chunk_size, **local_options)
        except BatchCalculationError as error:
            index = offset + error.details["index"]
            raise BatchCalculationError("Streaming calendar chunk failed; earlier chunks may have been yielded.",
                cause=error.underlying_exception, details={"index": index, "position": (index,), "label": (index,)}) from error
        yield BatchResult(result.values, tuple(BatchIssue(issue.index + offset, (issue.index + offset,),
            (issue.index + offset,), issue.error) for issue in result.errors),
            tuple(index + offset for index in result.missing), (len(chunk),))
        offset += len(chunk)


def is_business_day_batch(dates, calendars=None, *, indexes=None, **batch):
    if indexes is not None:
        if calendars is not None:
            raise BatchInputError("Supply calendars or pinned business-day indexes, not both.")
        from .cache import BusinessDayIndex
        def indexed(day, index):
            if not isinstance(index, BusinessDayIndex):
                raise BatchInputError("Expected a pinned BusinessDayIndex.")
            return index.contains(day)
        return batch_map(indexed, dates, indexes, **batch)
    from .business_days import _Engine
    engines, lock = {}, RLock()
    def calculate(day, calendar):
        identity = id(calendar)
        with lock:
            if identity not in engines:
                engines[identity] = _Engine(calendar)
        return engines[identity].eligible(day)
    return batch_map(calculate, dates, Scalar(None) if calendars is None else calendars, **batch)


def is_trading_day_batch(dates, calendars, **batch):
    return batch_map(lambda day, calendar: calendar.is_trading_day(day), dates, calendars, **batch)


def adjust_business_days_batch(dates, conventions="following", calendars=None, *, options=None, **batch):
    from .business_days import adjust_business_day
    return batch_map(lambda day, convention, calendar: adjust_business_day(day, convention, calendar, **(options or {})),
        dates, conventions, Scalar(None) if calendars is None else calendars, **batch)


def add_business_days_batch(dates, offsets, calendars=None, *, options=None, **batch):
    from .business_days import add_business_days
    return batch_map(lambda day, offset, calendar: add_business_days(day, offset, calendar, **(options or {})), dates, offsets, Scalar(None) if calendars is None else calendars, **batch)


def business_days_between_batch(starts, ends, calendars=None, *, options=None, indexes=None, **batch):
    if indexes is not None:
        if calendars is not None or options:
            raise BatchInputError("Pinned index counting uses half-open ranges without additional calendar options.")
        from .cache import BusinessDayIndex
        def indexed(start, end, index):
            if not isinstance(index, BusinessDayIndex):
                raise BatchInputError("Expected a pinned BusinessDayIndex.")
            return index.count(start, end)
        return batch_map(indexed, starts, ends, indexes, **batch)
    from .business_days import business_days_between
    return batch_map(lambda start, end, calendar: business_days_between(start, end, calendar, **(options or {})), starts, ends, Scalar(None) if calendars is None else calendars, **batch)


def get_sessions_batch(dates, calendars, *, options=None, **batch):
    from .sessions import get_session
    return batch_map(lambda day, calendar: get_session(calendar, day, **(options or {})), dates, calendars, **batch)


def trade_dates_for_timestamps_batch(timestamps, calendars, *, options=None, **batch):
    from .sessions import trade_date_for_timestamp
    return batch_map(lambda stamp, calendar: trade_date_for_timestamp(calendar, stamp, **(options or {})), timestamps, calendars, **batch)


def convert_timezones_batch(timestamps, timezones, *, source_timezones=None, options=None, **batch):
    from .timezones import convert_timezone
    return batch_map(lambda stamp, zone, source: convert_timezone(stamp, zone, source_tz=source, **(options or {})),
        timestamps, timezones, Scalar(None) if source_timezones is None else source_timezones, **batch)


def resolve_local_times_batch(timestamps, timezones, *, options=None, **batch):
    from .timezones import localise
    return batch_map(lambda stamp, zone: localise(stamp, zone, **(options or {})), timestamps, timezones, **batch)


def evaluate_date_rules_batch(anchors, rules, *, contexts=None, **batch):
    return batch_map(lambda anchor, rule, context: rule.evaluate(anchor, context=context), anchors, rules,
        Scalar(None) if contexts is None else contexts, **batch)


def get_holidays_batch(dates, calendars, *, options=None, **batch):
    from .holidays import get_holidays
    return batch_map(lambda day, calendar: get_holidays(calendar, day, **(options or {})), dates, calendars, **batch)


def elapsed_duration_batch(starts, ends, **batch):
    from .durations import elapsed_duration
    return batch_map(elapsed_duration, starts, ends, **batch)


def delivery_duration_batch(starts, ends, *, calendars=None, options=None, **batch):
    from .durations import delivery_duration
    return batch_map(lambda start, end, calendar: delivery_duration(start, end, calendar=calendar, **(options or {})),
        starts, ends, Scalar(None) if calendars is None else calendars, **batch)


def session_duration_batch(sessions, *, options=None, **batch):
    from .sessions import session_duration
    return batch_map(lambda session: session_duration(session, **(options or {})), sessions, **batch)


def get_calendar_versions_batch(histories, versions, **batch):
    from .versioning import get_version
    return batch_map(_history_mapper(get_version), histories, versions, **batch)


def get_calendar_snapshots_batch(histories, as_of, *, effective_dates=None, options=None, **batch):
    from .versioning import reconstruct_calendar_as_of
    calculate = _history_mapper(lambda history, cutoff, day: reconstruct_calendar_as_of(history, cutoff, effective_date=day, **(options or {})))
    return batch_map(calculate,
        histories, as_of, Scalar(None) if effective_dates is None else effective_dates, **batch)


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


__all__ = ["Scalar", "BatchIssue", "BatchResult", "batch_map", "iter_batches", "is_business_day_batch",
    "is_trading_day_batch", "adjust_business_days_batch", "add_business_days_batch", "business_days_between_batch",
    "get_sessions_batch", "trade_dates_for_timestamps_batch", "convert_timezones_batch", "resolve_local_times_batch",
    "evaluate_date_rules_batch", "get_holidays_batch", "elapsed_duration_batch", "delivery_duration_batch",
    "session_duration_batch", "get_calendar_versions_batch", "get_calendar_snapshots_batch"]
