"""Sparse temporal dependency matrices; no prices are fitted or inferred here."""

import itertools
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache

from ..exceptions import BackendUnavailableError
from ..types import TimeInterval
from .arithmetic import derive_period
from .decomposition import decompose_period
from .exceptions import *
from .types import decimal
from .weights.base import calculate_period_weights


@dataclass(frozen=True, slots=True)
class PeriodMatrix:
    row_ids: tuple[str, ...]
    column_ids: tuple[str, ...]
    entries: tuple[tuple[int, int, Decimal], ...]
    matrix_type: str = "aggregation"
    complete_rows: tuple[bool, ...] = ()

    def __post_init__(self):
        for name in ("row_ids", "column_ids", "complete_rows"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(
            self,
            "entries",
            tuple((r, c, decimal(value)) for r, c, value in self.entries),
        )
        if len(set(self.row_ids)) != len(self.row_ids) or len(
            set(self.column_ids)
        ) != len(self.column_ids):
            raise InvalidPartitionError("Matrix identities must be unique.")
        if self.complete_rows and len(self.complete_rows) != len(self.row_ids):
            raise InvalidPartitionError(
                "Row completeness metadata has the wrong dimensions."
            )
        seen = set()
        for row, column, value in self.entries:
            if (
                type(row) is not int
                or type(column) is not int
                or not 0 <= row < len(self.row_ids)
                or not 0 <= column < len(self.column_ids)
                or (row, column) in seen
            ):
                raise InvalidPartitionError("Invalid or duplicate sparse matrix entry.")
            seen.add((row, column))

    @property
    def shape(self):
        return len(self.row_ids), len(self.column_ids)

    @property
    def values(self):
        if self.shape[0] * self.shape[1] > 1000000:
            raise InvalidPartitionError(
                "Dense materialisation exceeds its limit; use sparse entries or an explicit sparse adapter."
            )
        rows = [[Decimal(0) for column in self.column_ids] for row in self.row_ids]
        for r, c, value in self.entries:
            rows[r][c] = value
        return tuple(tuple(row) for row in rows)

    def to_numpy(self, *, dtype=object):
        try:
            import numpy as np
        except ImportError as exc:
            raise BackendUnavailableError(
                "NumPy is an optional period-matrix dependency.", backend="numpy"
            ) from exc
        return np.asarray(self.values, dtype=dtype).reshape(self.shape)

    def to_pandas(self):
        try:
            import pandas as pd
        except ImportError as exc:
            raise BackendUnavailableError(
                "Pandas is an optional period-matrix dependency.", backend="pandas"
            ) from exc
        return pd.DataFrame(
            self.values, index=self.row_ids, columns=self.column_ids, dtype=object
        )

    def to_sparse(self, *, format="csr", allow_float=False):
        if not allow_float:
            raise InvalidPeriodWeightError(
                "SciPy storage requires explicit permission to convert Decimal weights to floats."
            )
        if format not in ("csr", "csc", "coo"):
            raise InvalidPartitionError("Sparse format must be csr/csc/coo.")
        try:
            from scipy.sparse import coo_matrix
        except ImportError as exc:
            raise BackendUnavailableError(
                "SciPy is an optional sparse-matrix dependency.", backend="scipy"
            ) from exc
        result = coo_matrix(
            (
                [float(v) for r, c, v in self.entries],
                ([r for r, c, v in self.entries], [c for r, c, v in self.entries]),
            ),
            shape=self.shape,
        )
        return result.asformat(format)

    def to_arrow(self):
        """Lossless decimal text with labelled sparse coordinates, without forced rounding."""
        try:
            import pyarrow as pa
        except ImportError as exc:
            raise BackendUnavailableError(
                "PyArrow is an optional matrix-table dependency.", backend="pyarrow"
            ) from exc
        return pa.table(
            {
                "period_id": [self.row_ids[r] for r, c, v in self.entries],
                "atomic_id": [self.column_ids[c] for r, c, v in self.entries],
                "decimal_value": [str(v) for r, c, v in self.entries],
            }
        )


@lru_cache(maxsize=8)
def _cached_grid(boundaries, period_fingerprints):
    # Fingerprints include information cutoff, timezone data and profile versions.
    return tuple(TimeInterval(a, b) for a, b in itertools.pairwise(boundaries) if a < b)


def clear_period_grid_cache():
    _cached_grid.cache_clear()


def period_grid_cache_statistics():
    return _cached_grid.cache_info()


def build_atomic_period_grid(
    periods,
    *,
    resolution=None,
    additional_boundaries=(),
    quantity_profiles=(),
    max_atoms=100000,
):
    periods = tuple(periods)
    if not periods:
        return ()
    if type(max_atoms) is not int or not 1 <= max_atoms <= 1000000:
        raise InvalidPartitionError("Invalid atomic grid bound.")
    boundaries = {p.start for p in periods} | {p.end for p in periods}
    for period in periods:
        boundaries.update(
            v
            for interval in period.eligible_intervals
            for v in (interval.start, interval.end)
        )
        if resolution is not None:
            components = decompose_period(period, frequency=resolution)
            boundaries.update(
                v for component in components for v in (component.start, component.end)
            )
    from ..lifecycle.types import instant

    boundaries.update(instant(value) for value in additional_boundaries)
    for quantity in quantity_profiles:
        boundaries.update((quantity.interval.start, quantity.interval.end))
    first, last = min(p.start for p in periods), max(p.end for p in periods)
    ordered = sorted(b for b in boundaries if first <= b <= last)
    if len(ordered) - 1 > max_atoms:
        raise InvalidPartitionError("Atomic grid exceeds its bounded size.")
    return _cached_grid(tuple(ordered), tuple(p.content_hash for p in periods))


def _atoms(values):
    atoms = tuple(
        p if isinstance(p, TimeInterval) else TimeInterval(p.start, p.end)
        for p in values
    )
    if any(atom.is_empty() for atom in atoms):
        raise InvalidPartitionError("Atomic intervals must be nonempty.")
    if tuple(sorted(atoms, key=lambda a: a.start)) != atoms or any(
        a.end > b.start for a, b in itertools.pairwise(atoms)
    ):
        raise OverlappingComponentsError(
            "Atomic intervals must be ordered and disjoint."
        )
    return atoms


def build_period_aggregation_matrix(
    periods, atomic_periods, *, weighting_method=None, require_complete=True, **measure
):
    periods = tuple(periods)
    atoms = _atoms(atomic_periods)
    entries = []
    complete = []
    starts = [a.start for a in atoms]
    ends = [a.end for a in atoms]
    for row, parent in enumerate(periods):
        components = []
        columns = []
        for column in range(
            bisect_right(ends, parent.start), bisect_left(starts, parent.end)
        ):
            atom = atoms[column]
            selected = parent.eligible_intervals.intersection(atom)
            if selected.is_empty():
                continue
            component = derive_period(
                parent,
                max(parent.start, atom.start),
                min(parent.end, atom.end),
                selected,
                operation=f"atom_{column}",
            )
            components.append(component)
            columns.append(column)
        result = calculate_period_weights(
            parent,
            components,
            method=weighting_method,
            require_complete=require_complete,
            **measure,
        )
        complete.append(result.is_complete)
        for column, weight in zip(columns, result.component_weights):
            if weight.normalised_weight:
                entries.append((row, column, weight.normalised_weight))
    return PeriodMatrix(
        tuple(p.period_id for p in periods),
        tuple(f"[{a.start.isoformat()},{a.end.isoformat()})" for a in atoms),
        tuple(entries),
        complete_rows=tuple(complete),
    )


def build_period_coverage_matrix(periods, atomic_periods):
    periods = tuple(periods)
    atoms = _atoms(atomic_periods)
    starts = [a.start for a in atoms]
    ends = [a.end for a in atoms]
    entries = tuple(
        (r, c, Decimal(1))
        for r, p in enumerate(periods)
        for c in range(bisect_right(ends, p.start), bisect_left(starts, p.end))
        if not p.eligible_intervals.intersection(atoms[c]).is_empty()
    )
    return PeriodMatrix(
        tuple(p.period_id for p in periods),
        tuple(f"[{a.start.isoformat()},{a.end.isoformat()})" for a in atoms),
        entries,
        "coverage",
    )


def validate_aggregation_matrix(matrix, *, tolerance=Decimal("1e-40")):
    if matrix.matrix_type != "aggregation":
        raise InvalidPeriodWeightError("Expected an aggregation matrix.")
    totals = [Fraction(0) for row in matrix.row_ids]
    for row, column, value in matrix.entries:
        if value < 0:
            raise NegativePeriodWeightError(
                "Ordinary aggregation matrices require nonnegative weights."
            )
        totals[row] += Fraction(value)
    for row, total in enumerate(totals):
        complete = not matrix.complete_rows or matrix.complete_rows[row]
        if (
            complete
            and abs(total - 1) > Fraction(tolerance)
            or not complete
            and total > 1 + Fraction(tolerance)
        ):
            raise InvalidPeriodWeightError(
                "Aggregation row weights disagree with coverage."
            )
    return True


def get_uncovered_atomic_intervals(periods, atomic_periods):
    periods = tuple(periods)
    from ..types import IntervalSet

    covered = IntervalSet(i for p in periods for i in p.eligible_intervals)
    return tuple(
        part
        for a in _atoms(atomic_periods)
        for part in IntervalSet((a,)).difference(covered)
    )


def reconstruct_period_from_atoms(period, atomic_periods, *, require_complete=True):
    """Restore eligibility from atoms without adding nominal-envelope gaps."""
    from ..types import IntervalSet

    selected = period.eligible_intervals.intersection(
        IntervalSet(_atoms(atomic_periods))
    )
    if require_complete and selected != period.eligible_intervals:
        raise MissingComponentError(
            "Atoms do not cover the complete period eligibility mask."
        )
    return derive_period(
        period, period.start, period.end, selected, operation="reconstruct_atoms"
    )


def get_uncovered_periods(periods, atomic_periods):
    from ..types import IntervalSet

    covered = IntervalSet(_atoms(atomic_periods))
    return tuple(
        p
        for p in periods
        if not p.eligible_intervals.is_empty()
        and p.eligible_intervals.intersection(covered).is_empty()
    )


def get_partially_covered_periods(periods, atomic_periods):
    from ..types import IntervalSet

    covered = IntervalSet(_atoms(atomic_periods))
    result = []
    for period in periods:
        selected = period.eligible_intervals.intersection(covered)
        if not selected.is_empty() and selected != period.eligible_intervals:
            result.append(period)
    return tuple(result)


def get_period_overlap_matrix(periods, other_periods=None, *, unit="second"):
    from .arithmetic import compatible
    from .weights.base import as_decimal, microseconds

    left = tuple(periods)
    right = left if other_periods is None else tuple(other_periods)
    if unit not in ("second", "hour"):
        raise IncompatibleWeightUnitError("Overlap unit must be second or hour.")
    entries = []
    for r, a in enumerate(left):
        for c, b in enumerate(right):
            compatible(a, b)
            value = sum(
                (
                    microseconds(i.duration)
                    for i in a.eligible_intervals.intersection(b.eligible_intervals)
                ),
                0,
            )
            if value:
                entries.append(
                    (
                        r,
                        c,
                        as_decimal(
                            Fraction(value, 1000000 if unit == "second" else 3600000000)
                        ),
                    )
                )
    return PeriodMatrix(
        tuple(p.period_id for p in left),
        tuple(p.period_id for p in right),
        tuple(entries),
        "overlap_" + unit,
    )


def get_common_period_resolution(periods):
    """Greatest exact elapsed-time divisor of all atomic segments, or None."""
    from datetime import timedelta
    from math import gcd

    from .weights.base import microseconds

    size = 0
    for atom in build_atomic_period_grid(periods):
        size = gcd(size, microseconds(atom.duration))
    return None if size == 0 else timedelta(microseconds=size)


def get_atomic_period_coverage(periods, atomic_periods):
    return build_period_coverage_matrix(periods, atomic_periods)


def get_sparse_aggregation_matrix(*args, format="csr", allow_float=False, **options):
    return build_period_aggregation_matrix(*args, **options).to_sparse(
        format=format, allow_float=allow_float
    )


build_period_weight_matrix = build_period_aggregation_matrix
get_period_membership_matrix = build_period_coverage_matrix
align_period_boundaries = build_atomic_period_grid
align_overlapping_periods = build_atomic_period_grid
partition_overlapping_periods = build_atomic_period_grid
align_periods = build_atomic_period_grid
align_delivery_profiles = build_atomic_period_grid
align_pricing_calendars = build_atomic_period_grid
align_quantity_profiles = build_atomic_period_grid
get_period_weight_matrix = build_period_aggregation_matrix
