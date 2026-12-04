"""Every preset agricultural constructor independently validates numeric parameters."""
import inspect
import pytest
from commodex.core.units import agricultural_specs as ag
from commodex.core.units.standards import reference_records
from tests.core.units.assays.test_nonfinite_defence import invalid_parameter_call


def numeric_cases():
    recipes={}
    for record in reference_records('agriculture'):
        name=record.id.split('.')[0]
        recipes.setdefault(name,record.constructor_arguments())
    result=[]
    for name,(args,kwargs) in recipes.items():
        cls=getattr(ag,name)
        for field,parameter in inspect.signature(cls).parameters.items():
            if not any(token in str(parameter.annotation) for token in ('float','Decimal')): continue
            result.append(pytest.param(cls,args,kwargs,field,id=name+'.'+field))
    return result


@pytest.mark.parametrize('cls,args,kwargs,field',numeric_cases())
@pytest.mark.parametrize('value',[float('nan'),float('inf'),float('-inf')],ids=['nan','positive-infinity','negative-infinity'])
@pytest.mark.parametrize('public',[True,False],ids=['public','local-physical-validator'])
def test_agricultural_nonfinite_numeric_parameters_fail_at_both_validation_layers(cls,args,kwargs,field,value,public):
    initializer=cls.__init__ if public else cls.__init__.__wrapped__
    bound=invalid_parameter_call(cls,initializer,args,kwargs,field,value)
    with pytest.raises(ValueError): initializer(*bound.args,**bound.kwargs)


@pytest.mark.parametrize('cls,args,kwargs,field',[case for case in numeric_cases()
    if case.values[3] not in {'reference_temp_c','thermal_expansion_coeff_per_c'}])
def test_negative_agricultural_density_moisture_quality_yield_and_packaging_are_invalid(cls,args,kwargs,field):
    bound=invalid_parameter_call(cls,cls.__init__.__wrapped__,args,kwargs,field,-1)
    with pytest.raises(ValueError): cls.__init__.__wrapped__(*bound.args,**bound.kwargs)
