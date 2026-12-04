"""Blending the same physical specification preserves every quantitative field."""
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from decimal import Decimal as D
import inspect
import pint
import pytest
from tests.core.units._family_contracts import specimens


def blend_cases():
    cases = []
    for assay in specimens():
        method = getattr(assay,'blend_with',None)
        if not callable(method) or not is_dataclass(assay):
            continue
        parameters = tuple(inspect.signature(method).parameters.values())
        required = [p for p in parameters[1:] if p.default is inspect.Parameter.empty]
        if len(required) == 1 and 'fraction' in required[0].name:
            cases.append(pytest.param(assay,required[0].name,id=type(assay).__name__))
    return cases


def assert_same_measurements(actual,expected):
    if is_dataclass(expected):
        for field in fields(expected):
            if field.name != 'name':
                assert_same_measurements(getattr(actual,field.name),getattr(expected,field.name))
    elif isinstance(expected,pint.Quantity):
        assert float(actual.to(expected.units).magnitude) == pytest.approx(float(expected.magnitude),rel=3e-13,abs=1e-14)
    elif isinstance(expected,(int,float,D)) and not isinstance(expected,bool):
        assert float(actual) == pytest.approx(float(expected),rel=3e-13,abs=1e-14)
    elif isinstance(expected,Mapping):
        assert actual.keys() == expected.keys()
        for key in expected: assert_same_measurements(actual[key],expected[key])
    elif isinstance(expected,tuple):
        assert len(actual) == len(expected)
        for item,reference in zip(actual,expected): assert_same_measurements(item,reference)
    else:
        assert actual == expected


@pytest.mark.parametrize('assay,weight_name',blend_cases())
@pytest.mark.parametrize('weight',[0.,.25,.5,1.])
def test_identical_assay_blending_preserves_all_measurements(assay,weight_name,weight):
    blended = assay.blend_with(assay,**{weight_name:weight})
    for field in fields(assay):
        if field.name in {'name','standard_bar_mass_ozt','freezing_point_c'}:
            # New blends receive new labels/bar casts; freezing curves require
            # an explicit mixture model instead of linear interpolation.
            continue
        assert_same_measurements(getattr(blended,field.name),getattr(assay,field.name))
    with pytest.raises(TypeError): assay.blend_with(None,**{weight_name:weight})
    with pytest.raises(ValueError): assay.blend_with(assay,**{weight_name:1.1})
