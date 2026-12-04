"""Price-denominator transformations obey financial linearity and finite inputs."""
from decimal import Decimal as D
import inspect
import math
import pytest
from tests.core.units._family_contracts import specimens


def scalar_price_methods():
    cases = []
    for assay in specimens():
        for name in dir(type(assay)):
            if name.startswith('_') or 'price' not in name:
                continue
            descriptor = inspect.getattr_static(type(assay),name)
            if not (inspect.isfunction(descriptor) or isinstance(descriptor,staticmethod)):
                continue
            parameters = tuple(inspect.signature(getattr(assay,name)).parameters.values())
            if not parameters or not any(token in str(parameters[0].annotation) for token in ('float','Decimal')):
                continue
            if any(p.default is inspect.Parameter.empty and p.kind not in (inspect.Parameter.VAR_POSITIONAL,inspect.Parameter.VAR_KEYWORD)
                   for p in parameters[1:]):
                continue
            cases.append(pytest.param(assay,name,id=type(assay).__name__+'.'+name))
    return cases


@pytest.mark.parametrize('assay,method_name',scalar_price_methods())
def test_price_transformations_are_additive_homogeneous_and_finite(assay,method_name):
    method = getattr(assay,method_name)
    assert method(0.) == 0
    two,five,seven = (float(method(value)) for value in (2.,5.,7.))
    assert math.isfinite(seven) and seven > 0
    assert seven == pytest.approx(two+five,rel=2e-14)
    assert five == pytest.approx(two*2.5,rel=2e-14)
    assert float(method(D(7))) == pytest.approx(seven,rel=2e-14)
    with pytest.raises(ValueError): method(float('inf'))
    with pytest.raises(ValueError): method(float('nan'))
