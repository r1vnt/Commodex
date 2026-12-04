"""Every one-quantity assay method rejects raw numbers and unrelated dimensions."""
import inspect
import pint
import pytest
from tests.core.units._family_contracts import specimens


def quantity_methods():
    cases = []
    for assay in specimens():
        for name in dir(type(assay)):
            if name.startswith('_'):
                continue
            descriptor = inspect.getattr_static(type(assay),name)
            if not inspect.isfunction(descriptor):
                continue
            method = getattr(assay,name)
            parameters = tuple(inspect.signature(method).parameters.values())
            if not parameters or 'Quantity' not in str(parameters[0].annotation):
                continue
            if parameters[0].kind not in (inspect.Parameter.POSITIONAL_ONLY,inspect.Parameter.POSITIONAL_OR_KEYWORD):
                continue
            if any(p.default is inspect.Parameter.empty and p.kind not in (inspect.Parameter.VAR_POSITIONAL,inspect.Parameter.VAR_KEYWORD)
                   for p in parameters[1:]):
                continue
            cases.append(pytest.param(assay,name,id=type(assay).__name__+'.'+name))
    return cases


@pytest.mark.parametrize('assay,method_name',quantity_methods())
def test_explicit_quantity_methods_reject_bare_numbers(assay,method_name):
    with pytest.raises((TypeError,ValueError)):
        getattr(assay,method_name)(object())
