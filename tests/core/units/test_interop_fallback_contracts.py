"""Duck-typed optional integrations preserve data without eager dependencies."""
from types import SimpleNamespace
import pytest

from commodex.core.units import interop as i, conversions as c, plugins, assays
from commodex.core.units.registry import Q_, ureg


class Series:
    def __init__(self, name, values):
        self.name, self.values = name, values
    def to_list(self):
        return self.values


def test_compatible_polars_series_does_not_require_alias_method():
    class Frame:
        def __getitem__(self, column):
            return Series(column, [1000, None])
        def with_columns(self, series):
            return series
    result = i.convert_polars_column(Frame(), 'mass', 'kg', 'mt')
    assert result.values == [1., None]


def test_compatible_labeled_array_without_copy_reconstructs_coordinates():
    class Array:
        def __init__(self, values, *, coords=None, dims=None, name=None, attrs=None):
            self.values, self.coords, self.dims, self.name, self.attrs = values, coords, dims, name, attrs
    source = Array([1000, None], coords=['a', 'b'], dims='sample', name='mass', attrs={'units': 'kg'})
    result = i.convert_xarray_dataarray(source, 'mt')
    assert result.values == [1., None]
    assert result.coords == source.coords
    assert result.attrs == {'units': 'mt'}


@pytest.mark.parametrize(('raw', 'use_numpy'), [
    ([1000., 2000.], False),
    ((1000., 2000.), False),
    ([1000., 2000.], True),
    (1000., False),
    (1000., True),
])
def test_lazy_chunk_mapper_accepts_arrays_sequences_and_scalars(raw, use_numpy):
    if use_numpy:
        np = pytest.importorskip("numpy")
        chunk = np.array(raw)
        expected = 1. if chunk.ndim == 0 else [1., 2.]
    else:
        chunk = raw
        expected = (1., 2.) if isinstance(raw, tuple) else ([1., 2.] if isinstance(raw, list) else 1.)

    class Lazy:
        def map_blocks(self, callback, **kwargs):
            return callback(chunk)
    result = i.convert_dask_collection(Lazy(), 'kg', 'mt')
    actual = result.tolist() if hasattr(result, "tolist") else result
    assert actual == expected


def test_lazy_chunk_mapper_preserves_list_like_array_type():
    class Array(list):
        def tolist(self):
            return list(self)
    class Lazy:
        def map_partitions(self, callback):
            return callback(Array([1000., 2000.]))
    result = i.convert_dask_collection(Lazy(), 'kg', 'mt')
    assert isinstance(result, Array) and result == [1., 2.]


def test_sparse_zero_probe_failure_cannot_assume_linearity(monkeypatch):
    original = c.convert
    def convert(quantity, target, **options):
        if quantity.magnitude == 0:
            raise ValueError('zero outside model domain')
        return original(quantity, target, **options)
    monkeypatch.setattr(c, 'convert', convert)
    affine, scale = i._probe_affine_and_scale(ureg.kg, ureg.mt, ureg, False, {})
    assert affine is True and scale == .001


def test_plugin_factory_and_assay_lazy_namespace_protocol():
    factory = lambda: SimpleNamespace(name='factory')
    assert plugins._ensure_validated_plugin_class(factory) is factory
    from commodex.core.units.assays.energy.petroleum import CrudeAssay
    assert assays.CrudeAssay is CrudeAssay
    with pytest.raises(AttributeError):
        assays.unknown_assay
