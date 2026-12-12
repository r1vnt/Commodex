"""Masked/sparse containers and Polars, xarray, and Dask interoperability contracts."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
import math
import pytest

import commodex.core.units as u
from commodex.core.units.advanced import (
    MaskedQuantity,
    SparseCOOBuffer,
    convert_dask_collection,
    convert_masked,
    convert_polars_column,
    convert_polars_series,
    convert_sparse,
    convert_xarray_dataarray,
)


def test_masked_quantity_and_masked_array_conversions():
    mq = MaskedQuantity([D(1), None, D(3)], [False, True, False], "metric_ton")
    assert mq.unmasked_values() == (D(1), D(3))
    out = convert_masked(mq, target_unit="kg")
    assert out.unmasked_values() == (D(1000), D(3000))
    assert out.mask == (False, True, False)

    # Tuple/sequence call style & positional source_unit fallback on MaskedQuantity
    seq_out = convert_masked([1.0, 999.0], [False, True], "kg", "g")
    assert seq_out.unmasked_values() == (1000.0,)
    assert convert_masked(mq, None, "kg").unmasked_values() == (D(1000), D(3000))

    # Duck-typed MaskedArray
    class FakeMaskedArray:
        def __init__(self, data, mask):
            self.data = data
            self.mask = mask

    fma_out = convert_masked(FakeMaskedArray([2.0, 0.0], [False, True]), source_unit="metric_ton", target_unit="kg")
    assert fma_out.unmasked_values() == (2000.0,)

    with pytest.raises(ValueError):
        MaskedQuantity([1.0], [False, True], "kg")
    with pytest.raises(ValueError):
        MaskedQuantity([None], [False], "kg")
    with pytest.raises(TypeError):
        convert_masked(mq)
    with pytest.raises(TypeError):
        convert_masked(FakeMaskedArray([1.0], [False]))
    with pytest.raises(TypeError):
        convert_masked([1.0, 2.0])


def test_sparse_coo_and_scipy_duck_conversions_and_affine_sparsity_guard():
    buf = SparseCOOBuffer(shape=(5,), indices=((1,), (4,)), data=(D(2), D(5)))
    scaled = convert_sparse(buf, "metric_ton", "kg")
    assert scaled.data == (D(2000), D(5000))
    assert scaled.to_dense_1d() == [D(0), D(2000), D(0), D(0), D(5000)]

    # Affine temperature / gauge pressure destroys zero-sparsity unless allow_densify=True
    with pytest.raises(u.UnsupportedConversionError, match="destroys sparsity"):
        convert_sparse(buf, "psig", "psia")
    densified = convert_sparse(buf, "psig", "psia", allow_densify=True)
    assert len(densified) == 5 and densified[0] > D(14)

    class FakeScipyCSR:
        def __init__(self, data):
            self.data = FakeVec(data)
            self.nnz = len(data)

        def copy(self):
            return FakeScipyCSR(list(self.data.vals))

        def toarray(self):
            return [list(self.data.vals)]

    class FakeVec:
        def __init__(self, vals):
            self.vals = vals

        def __mul__(self, factor):
            return [v * factor for v in self.vals]

    csr = FakeScipyCSR([1.0, 3.0])
    csr_out = convert_sparse(csr, "kg", "g")
    assert csr_out.data == [1000.0, 3000.0]
    with pytest.raises(u.UnsupportedConversionError):
        convert_sparse(csr, "psig", "psia")
    assert len(convert_sparse(csr, "psig", "psia", allow_densify=True)[0]) == 2

    with pytest.raises(ValueError):
        SparseCOOBuffer(shape=(0,), indices=(), data=())
    with pytest.raises(ValueError):
        SparseCOOBuffer(shape=(3,), indices=((0,),), data=(1.0, 2.0))
    with pytest.raises(ValueError):
        SparseCOOBuffer(shape=(3,), indices=((5,),), data=(1.0,))
    with pytest.raises(ValueError):
        SparseCOOBuffer(shape=(2, 2), indices=((0, 1),), data=(1.0,)).to_dense_1d()
    with pytest.raises(TypeError):
        convert_sparse([1, 2, 3], "kg", "g")


def test_polars_xarray_and_dask_duck_typed_interoperability():
    class MockPolarsSeries:
        def __init__(self, name, values):
            self.name = name
            self._values = list(values)

        def to_list(self):
            return list(self._values)

        def alias(self, new_name):
            return MockPolarsSeries(new_name, self._values)

    class MockPolarsFrame:
        def __init__(self, cols):
            self.cols = dict(cols)

        def __getitem__(self, key):
            return self.cols[key]

        def with_columns(self, series):
            return MockPolarsFrame({**self.cols, series.name: series})

    s = MockPolarsSeries("vol_bbl", [100.0, None, 200.0])
    s_mt = convert_polars_series(s, "bbl", "metric_ton", assay=u.CrudeAssay.brent())
    assert s_mt.name == "vol_bbl"
    assert s_mt.to_list()[1] is None and s_mt.to_list()[0] > 13.0

    df = MockPolarsFrame({"vol_bbl": s})
    df2 = convert_polars_column(df, "vol_bbl", "bbl", "metric_ton", alias="mass_mt", assay=u.CrudeAssay.brent())
    assert "mass_mt" in df2.cols

    with pytest.raises(TypeError):
        convert_polars_series([1, 2], "kg", "g")
    with pytest.raises(TypeError):
        convert_polars_column({"vol_bbl": s}, "vol_bbl", "bbl", "liter")

    # xarray DataArray duck type
    @dataclass
    class MockDataArray:
        values: list
        attrs: dict

        def copy(self, *, data=None):
            return MockDataArray(data if data is not None else self.values, dict(self.attrs))

    da = MockDataArray([[1.0, float("nan")], [2.0, 3.0]], {"units": "metric_ton", "standard_name": "cargo_mass"})
    da_kg = convert_xarray_dataarray(da, "kg")
    assert da_kg.attrs["units"] == "kilogram"
    assert da_kg.values[0][0] == 1000.0 and math.isnan(da_kg.values[0][1])

    with pytest.raises(TypeError):
        convert_xarray_dataarray([1.0], "kg")
    with pytest.raises(ValueError):
        convert_xarray_dataarray(MockDataArray([1.0], {}), "kg")

    # Lazy Dask Array (map_blocks) & Dask Series (map_partitions) without eager execution
    class LazyDaskArray:
        dtype = float

        def __init__(self, chunks, fn=None):
            self._chunks = chunks
            self._fn = fn
            self.computed = False

        def map_blocks(self, fn, dtype=float):
            return LazyDaskArray(self._chunks, fn)

        def compute(self):
            self.computed = True
            return [self._fn(c) for c in self._chunks]

    lazy_arr = LazyDaskArray([[1.0, 2.0], [3.0]])
    mapped = convert_dask_collection(lazy_arr, "metric_ton", "kg")
    assert not lazy_arr.computed
    assert mapped.compute() == [[1000.0, 2000.0], [3000.0]]

    class LazyDaskSeries:
        def __init__(self, parts, fn=None):
            self._parts = parts
            self._fn = fn

        def map_partitions(self, fn):
            return LazyDaskSeries(self._parts, fn)

        def compute(self):
            return [self._fn(p) for p in self._parts]

    assert convert_dask_collection(LazyDaskSeries([(1.0, 2.0)]), "kg", "g").compute() == [(1000.0, 2000.0)]
    with pytest.raises(TypeError):
        convert_dask_collection([1.0, 2.0], "kg", "g")
