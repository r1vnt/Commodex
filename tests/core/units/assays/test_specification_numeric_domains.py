"""Nonfinite material measurements cannot enter concrete specification records."""
from dataclasses import fields,replace
from decimal import Decimal as D
import pint
import pytest
from commodex.core.units import Q_
from commodex.core.units.assays.base import MaterialSpecification
from tests.core.units._family_contracts import specimens


def numeric_cases():
    result=[]
    for assay in specimens():
        if not isinstance(assay,MaterialSpecification): continue
        for field in fields(assay):
            if not field.init: continue
            value=getattr(assay,field.name)
            if isinstance(value,bool): continue
            if isinstance(value,(int,float,D,pint.Quantity)):
                result.append(pytest.param(assay,field.name,value,id=type(assay).__name__+'.'+field.name))
    return result


@pytest.mark.parametrize('assay,field,original',numeric_cases())
@pytest.mark.parametrize('token',['NaN','Infinity','-Infinity'])
def test_specification_constructor_rejects_nonfinite_numeric_or_quantity_fields(assay,field,original,token):
    if isinstance(original,pint.Quantity):
        bad=Q_(D(token) if isinstance(original.magnitude,D) else float(token),original.units)
    else:
        bad=D(token) if isinstance(original,D) else float(token)
    with pytest.raises((ValueError,TypeError)):
        replace(assay,**{field:bad})


@pytest.mark.parametrize('assay,field,original',[case for case in numeric_cases()
    if isinstance(case.values[2],pint.Quantity) and
       ('density' in case.values[1] or 'molar_mass' in case.values[1])])
@pytest.mark.parametrize('value',[0,-1])
def test_material_density_and_molar_mass_must_be_strictly_positive(assay,field,original,value):
    with pytest.raises((ValueError,TypeError)):
        replace(assay,**{field:Q_(D(value),original.units)})
