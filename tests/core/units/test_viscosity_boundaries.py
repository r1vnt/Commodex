"""Rheology pipeline domains, two-stage paths and dimensional failures."""
from commodex.core.units.config import conversion_policy as _test_conversion_policy
from decimal import Decimal as D
import pint
import pytest
import commodex.core.units as u
from commodex.core.units import conversions as c


@pytest.mark.parametrize('function,source,target', [(c.dynamic_to_kinematic_viscosity,'cP','cSt'),
                                                   (c.kinematic_to_dynamic_viscosity,'cSt','cP')])
def test_density_viscosity_equation_and_domain_contracts(function,source,target):
    value,density = u.Q_(D(10),source),u.Q_(D(1000),'kg/m^3')
    assert function(value,density).to(target).magnitude == 10
    with pytest.raises(TypeError): function(10,density)
    with pytest.raises(TypeError): function(value,1000)
    with pytest.raises(pint.DimensionalityError): function(u.Q_(1,'kg'),density)
    with pytest.raises(pint.DimensionalityError): function(value,u.Q_(1,'kg'))
    with pytest.raises(ValueError): function(u.Q_(0,source),density)
    with pytest.raises(ValueError): function(value,u.Q_(0,'kg/m^3'))
    with pytest.raises(pint.DimensionalityError): function(value,density,target_unit='kg')


@pytest.mark.parametrize('forward,inverse,unit,temperature,linear_factor', [
    (c.cst_to_sus,c.sus_to_cst,'SUS',100.,4.6324),
    (c.cst_to_sfs,c.sfs_to_cst,'SFS',122.,.4717),
])
def test_saybolt_quantity_and_scalar_regimes(forward,inverse,unit,temperature,linear_factor):
    for viscosity in (50.,1000.):
        reading = forward(u.Q_(D(str(viscosity)),'cSt'),temp_f=u.Q_(temperature,'degF'))
        restored = inverse(reading,temp_f=temperature)
        assert float(restored.to('cSt').magnitude) == pytest.approx(viscosity,rel=1e-12)
        assert inverse(forward(viscosity,temp_f=temperature),temp_f=temperature) == pytest.approx(viscosity,rel=1e-12)
        if viscosity == 1000:
            assert float(reading.magnitude) == pytest.approx(1000*linear_factor)
    with pytest.raises(pint.DimensionalityError): forward(u.Q_(100,'kg'),temp_f=temperature)
    with pytest.raises(pint.DimensionalityError): inverse(u.Q_(100, 'kg'),temp_f=temperature)
    with pytest.raises(pint.DimensionalityError): inverse(u.Q_(1000,unit),temp_f=temperature,target_unit='kg')
    with pytest.raises(ValueError): forward(.01,temp_f=temperature)
    with pytest.raises(ValueError): inverse(.01,temp_f=temperature)


def test_viscosity_requires_state_temperatures_and_furol_reference():
    for temperature in (u.Q_(100,'delta_degF'),-500.):
        with pytest.raises(ValueError): c.cst_to_sus(100,temp_f=temperature)
    for method in (c.cst_to_sfs,c.sfs_to_cst):
        with pytest.raises(ValueError): method(100,temp_f=100)
    with pytest.raises(ValueError): c._converters_viscosity_sus_temp_factor(-1e10)


@_test_conversion_policy('research')
@pytest.mark.parametrize('source,target', [('cP','cSt'),('cSt','cP'),('SUS','cP'),('SFS','SUS'),('cSt','SFS'),('SUS','cSt')])
def test_viscosity_dispatcher_records_every_pipeline_leg(source,target):
    density = u.Q_(D(1000),'kg/m^3')
    quantity = u.Q_(D(1000),source)
    result = c.convert_viscosity(quantity,target,density=density,temperature=u.Q_(122,'degF'),return_metadata=True)
    restored = c.convert_viscosity(result.quantity,source,density=density,temperature=122.)
    assert float(restored.magnitude) == pytest.approx(1000,rel=1e-12)
    assert result.conversion_path[0] == str(quantity.units)
    assert result.conversion_path[-1] == str(result.quantity.units)
    assert result.estimated == bool({source,target} & {'SUS','SFS'})
    assert c.convert_viscosity(quantity,target,density=density,temperature=122.).magnitude == result.quantity.magnitude


@_test_conversion_policy('research')
@pytest.mark.parametrize('source,target,error', [('cP','cSt',u.MissingAssayError),('cSt','cP',u.MissingAssayError),
    ('SUS','cSt',u.MissingReferenceConditionsError),('SFS','cSt',u.MissingReferenceConditionsError),
    ('cSt','SUS',u.MissingReferenceConditionsError),('cSt','SFS',u.MissingReferenceConditionsError),
    ('kg','cSt',pint.DimensionalityError),('cSt','kg',pint.DimensionalityError)])
def test_dispatcher_rejects_missing_density_temperature_and_nonviscosity_units(source,target,error):
    with pytest.raises(error): c.convert_viscosity(u.Q_(1000,source),target)


def test_same_regime_metadata_and_invalid_input():
    result = c.convert_viscosity(u.Q_(D(1),'cP'),'Pa*s',return_metadata=True)
    assert result.quantity.magnitude == D('.001') and result.classification == 'exact'
    assert c.convert_viscosity(u.Q_(D(1),'cP'),'Pa*s').magnitude == D('.001')
    with pytest.raises(TypeError): c.convert_viscosity(1,'cSt')
    with pytest.raises(ValueError): c.convert_viscosity(u.Q_(0,'cSt'),'cP')
