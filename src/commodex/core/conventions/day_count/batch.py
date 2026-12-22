"""Shape-preserving batch day counts using the scalar calculation engine.

Each function maps the matching scalar call from :mod:`.base` over columns
with Calendar's :func:`~commodex.core.calendar.batch.batch_map`. Lists, tuples,
NumPy arrays and pandas or polars columns broadcast together. A scalar input
applies to every row. Results keep the input's shape and exact values (Decimal
fractions, never floats). Batch options (``error_policy``, ``missing``,
``chunk_size``, ``workers``, ``output``, ``return_result``) pass through
unchanged. With ``error_policy='collect'`` one bad row does not discard the rest.

Calculator options (``calendar``, ``denominator``, ``frequency`` and so on)
apply to every row. Pass ``conventions`` instead of ``convention`` to vary the
convention by row.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...calendar.batch import Scalar, batch_map
from .base import _Convention, day_count, exposure, year_fraction
from .enums import CountBasis
from .registry import DEFAULT_REGISTRY, DayCountRegistry
from .types import DayCountContext

__all__ = [
    "day_count_batch",
    "exposure_batch",
    "year_fraction_batch",
]

_BATCH_KEYS = frozenset({"error_policy", "missing", "chunk_size", "workers", "output", "return_result"})


def _split(options: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    batch = {k: v for k, v in options.items() if k in _BATCH_KEYS}
    scalar = {k: v for k, v in options.items() if k not in _BATCH_KEYS}
    return scalar, batch


def _run(function, starts, ends, convention, conventions, kwargs, batch):
    if conventions is not None:
        if convention is not None:
            raise ValueError("Choose a scalar convention or a conventions column")
        return batch_map(
            lambda start, end, conv: function(start, end, conv, **kwargs),
            starts, ends, conventions, **batch,
        )
    # Scalar() stops batch_map treating a definition or name as a column.
    fixed = Scalar(convention)
    return batch_map(
        lambda start, end, conv: function(start, end, conv, **kwargs),
        starts, ends, fixed, **batch,
    )


def year_fraction_batch(
    starts, ends, convention: _Convention | None = None, *,
    conventions=None, context: DayCountContext | None = None,
    registry: DayCountRegistry = DEFAULT_REGISTRY, **options: Any,
):
    """Signed year fractions for each (start, end) row."""
    scalar, batch = _split(options)
    kwargs = {"context": context, "registry": registry, **scalar}
    return _run(year_fraction, starts, ends, convention, conventions, kwargs, batch)


def day_count_batch(
    starts, ends, convention: _Convention | None = "ACT/360", *,
    conventions=None, context: DayCountContext | None = None,
    registry: DayCountRegistry = DEFAULT_REGISTRY, **options: Any,
):
    """Signed convention numerators for each (start, end) row."""
    scalar, batch = _split(options)
    kwargs = {"context": context, "registry": registry, **scalar}
    if conventions is not None and convention == "ACT/360":
        convention = None  # the default yields to an explicit column
    return _run(day_count, starts, ends, convention, conventions, kwargs, batch)


def exposure_batch(
    starts, ends, basis: CountBasis | str | None = None, *,
    convention: _Convention | None = None, context: DayCountContext | None = None,
    registry: DayCountRegistry = DEFAULT_REGISTRY, calendar=None, profile=None,
    **options: Any,
):
    """A :class:`~.types.DayCountResult` per row, for one basis or one convention."""
    scalar, batch = _split(options)
    return batch_map(
        lambda start, end: exposure(
            start, end, basis, convention=convention, context=context,
            registry=registry, calendar=calendar, profile=profile, **scalar,
        ),
        starts, ends, **batch,
    )
