"""Gas reference-state conservation and independently derived sensitivities."""
import commodex.core.units.conversions as _domain_conversions
from dataclasses import replace
from decimal import Decimal as D
import math
import pytest
import commodex.core.units as u
from commodex.core.units import conversions as c


def state(**changes):
    values = dict(temperature=u.Q_(D(300),'K'),absolute_pressure=u.Q_(D(100000),'Pa'),
                  compressibility_factor=D(1),water_mole_fraction=D(0))
    values.update(changes)
    return u.GasReferenceConditions(**values)


@pytest.mark.parametrize('quantity,source,target,options,error', [
    (1,state(),state(),{},TypeError),(u.Q_(1,'m^3'),None,state(),{},TypeError),
    (u.Q_(-1,'m^3'),state(),state(),{},ValueError),
    (u.Q_(1,'m^3'),state(compressibility_factor=None),state(),{},ValueError),
    (u.Q_(1,'m^3'),state(),state(compressibility_factor=None),{},ValueError),
    (u.Q_(1,'m^3'),state(),state(),{'conserve':'unknown'},ValueError),
    (u.Q_(1,'m^3'),state(water_mole_fraction=None),state(),{},ValueError),
    (u.Q_(1,'m^3'),state(),state(water_mole_fraction=D('.1')),{'conserve':'total_gas'},ValueError),
])
def test_invalid_gas_reference_routes_fail_before_returning_a_volume(quantity,source,target,options,error):
    with pytest.raises(error): _domain_conversions.convert_gas_reference_volume(quantity,'m^3',source=source,target=target,**options)


def test_float_overflow_in_gas_law_scaling_is_reported():
    source = state(absolute_pressure=u.Q_(D('1e308'),'Pa'))
    with pytest.raises(ValueError,match='numeric representation'):
        _domain_conversions.convert_gas_reference_volume(u.Q_(1e308,'m^3'),'m^3',source=source,target=state())


@pytest.mark.parametrize('parameter,sigma', [('source_pressure',D(100)),('target_pressure',D(100)),
    ('source_temperature',D(1)),('target_temperature',D(1)),('z_source',D('.01')),('z_target',D('.01'))])
def test_gas_reference_sensitivity_matches_logarithmic_derivatives(parameter,sigma):
    source = state()
    result = _domain_conversions.convert_gas_reference_volume(u.Q_(D(10),'m^3'),'m^3',source=source,target=source,
        return_metadata=True,uncertainties={parameter:sigma})
    denominator = D(100000) if parameter.endswith('pressure') else D(300) if parameter.endswith('temperature') else D(1)
    expected = D(10)*sigma/denominator
    assert float(result.uncertainty) == pytest.approx(float(expected),rel=2e-8)
    assert result.quantity.magnitude == 10 and result.classification == 'state_and_model_dependent'


@pytest.mark.parametrize('explicit_z',[False,True])
def test_actual_to_standard_eos_and_explicit_z_sensitivity_paths(explicit_z):
    options = {'z_actual':1.,'z_standard':1.} if explicit_z else {}
    result = _domain_conversions.convert_actual_to_standard_gas_volume(u.Q_(D(10),'m^3'),u.Q_(D(100000),'Pa'),u.Q_(D(300),'K'),
        method='ideal',target_standard='iso15',return_metadata=True,
        uncertainties={'z_actual':D('.01'),'z_standard':D('.01')},**options)
    expected = D(10)*D(100000)/D(101325)*D('288.15')/300
    assert float(result.quantity.magnitude) == pytest.approx(float(expected),rel=1e-13)
    assert float(result.uncertainty) == pytest.approx(float(expected)*math.sqrt(2)*.01,rel=2e-8)


def test_standard_to_actual_metadata_and_invalid_z_are_explicit():
    result = _domain_conversions.convert_standard_to_actual_gas_volume(u.Q_(D(10),'Sm3'),u.Q_(D(100000),'Pa'),u.Q_(D(300),'K'),
        source_standard='iso15',method='ideal',return_metadata=True)
    assert result.method == 'convert_standard_to_actual_gas_volume:ideal'
    expected = D(10)*D(101325)/D(100000)*300/D('288.15')
    assert float(result.quantity.magnitude) == pytest.approx(float(expected),rel=1e-13)
    for options in ({'z_actual':0,'z_standard':1},{'z_actual':1,'z_standard':0}):
        with pytest.raises(ValueError):
            _domain_conversions.convert_standard_to_actual_gas_volume(u.Q_(1,'Sm3'),u.Q_(100,'kPa'),u.Q_(300,'K'),source_standard='iso15',**options)
    with pytest.raises(ValueError):
        _domain_conversions.convert_standard_to_actual_gas_volume(u.Q_(1,'Sm3'),u.Q_(100,'kPa'),u.Q_(300,'K'),source_standard='unknown')
