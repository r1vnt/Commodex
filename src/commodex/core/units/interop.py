"""Sparse/masked array conversions and Polars, xarray, and Dask interoperability."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
import math
from typing import Any
import pint

from commodex.core.units.exceptions import UnsupportedConversionError
from commodex.core.units.registry import get_active_registry, parse_unit


@dataclass(frozen=True, slots=True)
class MaskedQuantity:
    """Masked vector of commodity quantities preserving invalid/missing slots."""

    values: tuple[Decimal | float, ...]
    mask: tuple[bool, ...]
    units: pint.Unit

    def __init__(
        self,
        values: Sequence[Decimal | float | int | None],
        mask: Sequence[bool],
        unit: str | pint.Unit,
    ) -> None:
        if len(values) != len(mask):
            raise ValueError("MaskedQuantity values and mask must have identical lengths.")
        reg = get_active_registry()
        parsed_u = parse_unit(unit, registry=reg)
        norm_vals: list[Decimal | float] = []
        norm_mask = tuple(bool(m) for m in mask)
        for v, is_masked in zip(values, norm_mask):
            if is_masked:
                norm_vals.append(float("nan") if not isinstance(v, Decimal) else Decimal("0"))
            else:
                if v is None or isinstance(v, bool) or not math.isfinite(float(v)):
                    raise ValueError("Unmasked MaskedQuantity entries must be finite numbers.")
                norm_vals.append(v if isinstance(v, Decimal) else float(v))
        object.__setattr__(self, "values", tuple(norm_vals))
        object.__setattr__(self, "mask", norm_mask)
        object.__setattr__(self, "units", parsed_u)

    def unmasked_values(self) -> tuple[Decimal | float, ...]:
        return tuple(v for v, m in zip(self.values, self.mask) if not m)


def convert_masked(
    values: Any,
    mask: Sequence[bool] | None = None,
    source_unit: str | pint.Unit | None = None,
    target_unit: str | pint.Unit | None = None,
    **options: Any,
) -> Any:
    """Convert a ``MaskedQuantity``, ``numpy.ma.MaskedArray``, or ``(values, mask)`` sequence."""
    from commodex.core.units.conversions import convert

    reg = get_active_registry()
    if isinstance(values, MaskedQuantity):
        if target_unit is None and source_unit is not None:
            target_unit = source_unit
        if target_unit is None:
            raise TypeError("target_unit is required when converting a MaskedQuantity.")
        dst = parse_unit(target_unit, registry=reg)
        out_vals: list[Decimal | float] = []
        for v, is_masked in zip(values.values, values.mask):
            if is_masked:
                out_vals.append(v)
            else:
                out_vals.append(convert(reg.Quantity(v, values.units), dst, **options).magnitude)
        return MaskedQuantity(out_vals, values.mask, dst)

    # Duck-typed support for numpy.ma.MaskedArray
    if hasattr(values, "mask") and hasattr(values, "data") and mask is None:
        if source_unit is None or target_unit is None:
            raise TypeError("source_unit and target_unit are required for MaskedArray conversion.")
        raw_data = values.data.tolist() if callable(getattr(values.data, "tolist", None)) else list(values.data)
        raw_mask = values.mask.tolist() if callable(getattr(values.mask, "tolist", None)) else (
            [bool(values.mask)] * len(raw_data) if isinstance(values.mask, bool) else list(values.mask)
        )
        converted_mq = convert_masked(MaskedQuantity(raw_data, raw_mask, source_unit), target_unit=target_unit, **options)
        ma_cls = getattr(type(values), "__module__", "")
        if "numpy" in ma_cls:
            import numpy as np  # pragma: no cover

            return np.ma.array(converted_mq.values, mask=converted_mq.mask)  # pragma: no cover
        return converted_mq

    if mask is None or source_unit is None or target_unit is None:
        raise TypeError("Supply (values, mask, source_unit, target_unit) or a MaskedQuantity.")
    return convert_masked(MaskedQuantity(values, mask, source_unit), target_unit=target_unit, **options)


@dataclass(frozen=True, slots=True)
class SparseCOOBuffer:
    """Lightweight coordinate-format (COO) sparse tensor for zero-dependency sparse conversions."""

    shape: tuple[int, ...]
    indices: tuple[tuple[int, ...], ...]
    data: tuple[Decimal | float, ...]

    def __post_init__(self) -> None:
        if not self.shape or any(dim <= 0 for dim in self.shape):
            raise ValueError("SparseCOOBuffer shape dimensions must be positive integers.")
        if len(self.indices) != len(self.data):
            raise ValueError("SparseCOOBuffer indices and data must have equal lengths.")
        for idx in self.indices:
            if len(idx) != len(self.shape) or any(c < 0 or c >= d for c, d in zip(idx, self.shape)):
                raise ValueError(f"Index {idx} out of bounds for shape {self.shape}.")

    def to_dense_1d(self) -> list[Decimal | float]:
        if len(self.shape) != 1:
            raise ValueError("to_dense_1d requires a 1-D SparseCOOBuffer.")
        zero: Decimal | float = Decimal(0) if any(isinstance(v, Decimal) for v in self.data) else 0.0
        out = [zero for _ in range(self.shape[0])]
        for (i,), val in zip(self.indices, self.data):
            out[i] = val
        return out


def _probe_affine_and_scale(
    src: pint.Unit,
    dst: pint.Unit,
    reg: pint.UnitRegistry,
    use_decimal: bool,
    options: dict[str, Any],
) -> tuple[bool, Decimal | float]:
    from commodex.core.units.conversions import convert

    zero_val: Decimal | float = Decimal(0) if use_decimal else 0.0
    one_val: Decimal | float = Decimal(1) if use_decimal else 1.0
    try:
        z_out = convert(reg.Quantity(zero_val, src), dst, **options).magnitude
        is_affine = abs(float(z_out)) > 1e-15
    except Exception:
        is_affine = True
    unit_out = convert(reg.Quantity(one_val, src), dst, **options).magnitude
    return is_affine, unit_out


def convert_sparse(
    sparse_data: Any,
    source_unit: str | pint.Unit,
    target_unit: str | pint.Unit,
    *,
    allow_densify: bool = False,
    **options: Any,
) -> Any:
    """Convert a ``SparseCOOBuffer`` or ``scipy.sparse`` matrix in ``O(nnz)`` without densifying.

    Rejects affine/offset conversions (e.g. ``degC -> K`` or ``psig -> psia``) where
    ``f(0) != 0`` would destroy zero-sparsity, unless ``allow_densify=True``.
    """
    from commodex.core.units.conversions import convert

    reg = get_active_registry()
    src = parse_unit(source_unit, registry=reg)
    dst = parse_unit(target_unit, registry=reg)

    if isinstance(sparse_data, SparseCOOBuffer):
        use_dec = any(isinstance(v, Decimal) for v in sparse_data.data)
        is_affine, scale = _probe_affine_and_scale(src, dst, reg, use_dec, options)
        if is_affine:
            if not allow_densify:
                raise UnsupportedConversionError(
                    f"Conversion {src} -> {dst} has non-zero offset at 0 and destroys sparsity; pass allow_densify=True."
                )
            dense = sparse_data.to_dense_1d()
            return [convert(reg.Quantity(v, src), dst, **options).magnitude for v in dense]
        new_data = tuple(v * scale for v in sparse_data.data)
        return SparseCOOBuffer(sparse_data.shape, sparse_data.indices, new_data)

    # Duck-typed scipy.sparse matrix (.data, .copy(), .nnz)
    if hasattr(sparse_data, "data") and callable(getattr(sparse_data, "copy", None)) and hasattr(sparse_data, "nnz"):
        is_affine, scale = _probe_affine_and_scale(src, dst, reg, False, options)
        if is_affine:
            if not allow_densify or not callable(getattr(sparse_data, "toarray", None)):
                raise UnsupportedConversionError(
                    f"Conversion {src} -> {dst} has non-zero offset at 0 and destroys sparsity."
                )
            dense_arr = sparse_data.toarray()
            return [[convert(reg.Quantity(float(v), src), dst, **options).magnitude for v in row] for row in dense_arr]
        cloned = sparse_data.copy()
        cloned.data = cloned.data * float(scale)
        return cloned

    raise TypeError(f"Unsupported sparse container: {type(sparse_data).__name__}.")


def convert_polars_series(
    series: Any,
    source_unit: str | pint.Unit,
    target_unit: str | pint.Unit,
    **options: Any,
) -> Any:
    """Convert a ``polars.Series`` (or Series-compatible object) preserving nulls and name."""
    from commodex.core.units.conversions import convert

    if not callable(getattr(series, "to_list", None)):
        raise TypeError("Expected a Polars Series or Series-compatible object implementing to_list().")
    reg = get_active_registry()
    src = parse_unit(source_unit, registry=reg)
    dst = parse_unit(target_unit, registry=reg)
    raw_values = series.to_list()
    converted = [
        None if val is None else float(convert(reg.Quantity(val, src), dst, **options).magnitude)
        for val in raw_values
    ]
    name = getattr(series, "name", "")
    # Construct matching Series via type(series)(name, converted)
    return type(series)(name, converted)


def convert_polars_column(
    frame: Any,
    column: str,
    source_unit: str | pint.Unit,
    target_unit: str | pint.Unit,
    *,
    alias: str | None = None,
    **options: Any,
) -> Any:
    """Convert a named column on a ``polars.DataFrame`` (or compatible frame) returning a new frame."""
    out_col = alias or column
    series = frame[column]
    converted_series = convert_polars_series(series, source_unit, target_unit, **options)
    if callable(getattr(converted_series, "alias", None)):
        converted_series = converted_series.alias(out_col)
    if callable(getattr(frame, "with_columns", None)):
        return frame.with_columns(converted_series)
    raise TypeError("Expected a Polars DataFrame implementing __getitem__ and with_columns().")


def convert_xarray_dataarray(
    data_array: Any,
    target_unit: str | pint.Unit,
    *,
    source_unit: str | pint.Unit | None = None,
    **options: Any,
) -> Any:
    """Convert an ``xarray.DataArray`` (or compatible labeled array) updating CF ``attrs['units']``."""
    from commodex.core.units.conversions import convert

    if not hasattr(data_array, "values") or not hasattr(data_array, "attrs"):
        raise TypeError("Expected an xarray.DataArray or compatible object with .values and .attrs.")
    reg = get_active_registry()
    raw_src = source_unit if source_unit is not None else data_array.attrs.get("units")
    if raw_src is None:
        raise ValueError("Supply source_unit or set data_array.attrs['units'].")
    src = parse_unit(raw_src, registry=reg)
    dst = parse_unit(target_unit, registry=reg)

    def _convert_nested(v: Any) -> Any:
        if isinstance(v, (list, tuple)):
            return [_convert_nested(item) for item in v]
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return v
        return float(convert(reg.Quantity(v, src), dst, **options).magnitude)

    vals = data_array.values
    raw_list = vals.tolist() if callable(getattr(vals, "tolist", None)) else vals
    converted_vals = _convert_nested(raw_list)
    new_attrs = dict(data_array.attrs)
    new_attrs["units"] = str(dst)

    if callable(getattr(data_array, "copy", None)):
        cloned = data_array.copy(data=converted_vals)
        cloned.attrs = new_attrs
        return cloned
    return type(data_array)(
        converted_vals,
        coords=getattr(data_array, "coords", None),
        dims=getattr(data_array, "dims", None),
        name=getattr(data_array, "name", None),
        attrs=new_attrs,
    )


def convert_dask_collection(
    collection: Any,
    source_unit: str | pint.Unit,
    target_unit: str | pint.Unit,
    **options: Any,
) -> Any:
    """Convert a lazy Dask Array (``map_blocks``) or Dask Series/DataFrame (``map_partitions``) lazily."""
    from commodex.core.units.conversions import convert

    reg = get_active_registry()
    src = parse_unit(source_unit, registry=reg)
    dst = parse_unit(target_unit, registry=reg)

    def _chunk_mapper(chunk: Any) -> Any:
        if callable(getattr(chunk, "tolist", None)):
            flat = chunk.tolist()
            if isinstance(flat, list):
                out = [float(convert(reg.Quantity(v, src), dst, **options).magnitude) for v in flat]
                return type(chunk)(out) if not hasattr(chunk, "dtype") else chunk * 0 + out
        if isinstance(chunk, (list, tuple)):
            return type(chunk)(float(convert(reg.Quantity(v, src), dst, **options).magnitude) for v in chunk)
        return float(convert(reg.Quantity(chunk, src), dst, **options).magnitude)

    if callable(getattr(collection, "map_blocks", None)):
        return collection.map_blocks(_chunk_mapper, dtype=getattr(collection, "dtype", float))
    if callable(getattr(collection, "map_partitions", None)):
        return collection.map_partitions(_chunk_mapper)
    raise TypeError("Expected a lazy Dask collection implementing map_blocks() or map_partitions().")


__all__ = (
    "MaskedQuantity",
    "SparseCOOBuffer",
    "convert_dask_collection",
    "convert_masked",
    "convert_polars_column",
    "convert_polars_series",
    "convert_sparse",
    "convert_xarray_dataarray",
)
