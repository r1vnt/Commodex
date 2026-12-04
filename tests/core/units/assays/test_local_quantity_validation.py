"""Class-local physical validators require quantities of the declared dimension."""
import inspect
import pint
import pytest
from commodex.core.units import Q_
from tests.core.units._family_contracts import specimens


def validators():
    result=[]
    for assay in specimens():
        for name in dir(type(assay)):
            if not name.startswith('_validate_'): continue
            descriptor=inspect.getattr_static(type(assay),name)
            if not (inspect.isfunction(descriptor) or isinstance(descriptor,staticmethod)): continue
            parameters=tuple(inspect.signature(getattr(assay,name)).parameters.values())
            if not parameters or 'Quantity' not in str(parameters[0].annotation): continue
            if any(p.default is inspect.Parameter.empty and p.kind not in (p.VAR_POSITIONAL,p.VAR_KEYWORD)
                   for p in parameters[1:]): continue
            result.append(pytest.param(assay,name,id=type(assay).__name__+'.'+name))
    return result


@pytest.mark.parametrize('assay,name',validators())
@pytest.mark.parametrize('invalid',[None,object()],ids=['null','unsupported-object'])
def test_local_quantity_validators_reject_missing_or_unsupported_values(assay,name,invalid):
    with pytest.raises((TypeError,ValueError)):
        getattr(assay,name)(invalid)


@pytest.mark.parametrize('assay,name',validators())
def test_local_quantity_validators_reject_incompatible_physical_dimensions(assay,name):
    with pytest.raises((pint.DimensionalityError,ValueError)):
        getattr(assay,name)(Q_(1,'second'))
