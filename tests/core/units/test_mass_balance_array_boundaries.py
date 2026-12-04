"""Elementwise conservation cannot lose shape, magnitude, or numeric precision."""
from array import array
from decimal import Decimal as D, localcontext
import inspect
import pytest
from commodex.core.units import validation as v


@pytest.mark.parametrize('out,source,expected', [
    (D('1e10000'),D('1e10000'),False),
    (D('2e10000'),D('1e10000'),True),
    (-D('1e10000'),D('1e10000'),True),
    ([1,2],[1,3],False),([1,4],[1,3],True),
    ([[1,2],[3,4]],[[1,2],[3,3]],True),
    (array('d',[1,2]),array('d',[1,3]),False),
])
def test_conservation_comparison_keeps_extreme_values_and_each_array_element(out,source,expected):
    assert v._max_scalar_comparison_exceeded(out,source) is expected


@pytest.mark.parametrize('out,source', [([1,200],[1]),([1],[1,2]),([[1,2]],[[1]]),(1,[1]),([1],1)])
def test_mismatched_conservation_shapes_fail_instead_of_truncating(out,source):
    with pytest.raises(ValueError,match='shape'):
        v._max_scalar_comparison_exceeded(out,source)


def test_numpy_scalar_and_multidimensional_conservation():
    np=pytest.importorskip('numpy')
    assert v._max_scalar_comparison_exceeded(np.float32(2),np.float32(1))
    assert not v._max_scalar_comparison_exceeded(np.float32(.5),np.float32(1))
    assert v._max_scalar_comparison_exceeded(np.array([[1,2],[3,5]]),np.array([[1,2],[3,4]]))


def test_mass_comparison_is_independent_of_callers_decimal_precision():
    with localcontext() as context:
        context.prec=3
        assert not v._max_scalar_comparison_exceeded(D('1.2345'),D('1.2345'))
        assert v._max_scalar_comparison_exceeded(D('1.2356'),D('1.2345'))
        assert context.prec == 3


def test_argument_ordering_keeps_variadic_and_keyword_quantities():
    def method(self,first,*others,**options): pass
    owner=object()
    signature=inspect.signature(method)
    assert v._ordered_call_values(signature,owner,(1,2,3),{'last':4}) == (1,2,3,4)
    # Binding errors are left to the actual method call; validation still sees every value.
    assert v._ordered_call_values(signature,owner,(1,),{'first':2}) == (1,2)
