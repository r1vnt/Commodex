"""Gas calorific calculations preserve explicit metering and combustion states."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
import pint
from commodex.core.units import Q_, GasReferenceConditions
from commodex.core.units import heat_content as h
from commodex.core.units.exceptions import (MissingReferenceConditionsError,
    IncompatibleAnalyticalBasisError,StandardsApplicabilityError)


def reference(**changes):
    fields=dict(temperature=Q_(D(300),'K'),absolute_pressure=Q_(D(100000),'Pa'),
                compressibility_factor=D(1),water_mole_fraction=D(0))
    fields.update(changes)
    return GasReferenceConditions(**fields)


@pytest.mark.parametrize('basis',['HHV','LHV'])
@pytest.mark.parametrize('real',[False,True])
def test_calorific_value_obeys_independent_ideal_volume_and_declared_z_scaling(basis,real):
    state=reference(compressibility_factor=D('.98') if real else D(1))
    initial=h.calculate_gas_calorific_value({'CH4':D(1)},basis=basis,real_gas=real,reference_conditions=state)
    hot=h.calculate_gas_calorific_value({'CH4':D(1)},basis=basis,real_gas=real,
                                      reference_conditions=replace(state,temperature=Q_(D(600),'K')))
    compressed=h.calculate_gas_calorific_value({'CH4':D(1)},basis=basis,real_gas=real,
                                      reference_conditions=replace(state,absolute_pressure=Q_(D(200000),'Pa')))
    assert hot.units==initial.units==compressed.units
    assert float(hot.magnitude/initial.magnitude)==pytest.approx(.5)
    assert float(compressed.magnitude/initial.magnitude)==pytest.approx(2)


@pytest.mark.parametrize('standard,reference_label',[('ISO_6976','iso15'),('ISO_6976','din0'),
    ('ISO_6976','gost20'),('GPA_2172','atm60f'),('GPA_2172','ferc'),('GPA_2172','tx')])
@pytest.mark.parametrize('basis',['HHV','LHV'])
def test_named_metering_conditions_and_explicit_composition_normalization(standard,reference_label,basis):
    options=dict(standard=standard,reference_conditions=reference_label,real_gas=False,basis=basis)
    initial=h.calculate_gas_calorific_value({'CH4':D(1)},**options)
    normalized=h.calculate_gas_calorific_value({'CH4':D(3)},normalize_composition=True,**options)
    duplicated=h.calculate_gas_calorific_value({'CH4':D('.25'),' CH4 ':D('.75'),'N2':D(0)},**options)
    assert normalized==initial==duplicated
    assert initial.magnitude>0 and isinstance(initial.magnitude,D)


@pytest.mark.parametrize('composition,options,error', [
    ({},{},ValueError),([] ,{},ValueError),({'UNKNOWN':1},{},ValueError),({1:1},{},ValueError),
    ({'CH4':-1},{},ValueError),({'CH4':0},{},ValueError),({'CH4':2},{},ValueError),
    ({'CH4':1},{'normalize_composition':1},TypeError),({'CH4':1},{'real_gas':1},TypeError),
    ({'CH4':1},{'standard':'unknown'},ValueError),({'CH4':1},{'basis':'unknown'},ValueError),
    ({'CH4':D('.9'),'H2O':D('.1')},{},ValueError),
    ({'N2':1},{},ValueError),({'N2':1},{'standard':'GPA_2172'},ValueError),
    ({'CH4':1},{'reference_conditions':'unknown'},ValueError),
    ({'CH4':1},{'reference_conditions':'din0'},StandardsApplicabilityError),
    ({'CH4':1},{'standard':'GPA_2172','reference_conditions':'iso15'},ValueError),
    ({'CH4':1},{'reference_conditions':reference(water_mole_fraction=D('.01'))},StandardsApplicabilityError),
    ({'CH4':1},{'reference_conditions':reference(compressibility_factor=None)},MissingReferenceConditionsError),
    ({'CH4':1},{'real_gas':False,'reference_conditions':reference(compressibility_factor=D('.98'))},IncompatibleAnalyticalBasisError),
    ({'CH4':1},{'reference_conditions':reference(combustion_reference_temperature=Q_(D(298.15),'K'))},StandardsApplicabilityError),
])
def test_calorific_value_rejects_invalid_composition_and_conflicting_metering_state(composition,options,error):
    with pytest.raises(error): h.calculate_gas_calorific_value(composition,**options)


@pytest.mark.parametrize('state', [reference(),reference(standard_id='custom-certificate')])
def test_geometric_and_tagged_volume_reference_labels_require_consistent_states(state):
    value=h._converters_energy_resolve_gas_reference_label(Q_(1,'m^3').units,state)
    assert value == (state.standard_id or '300K_100000Pa')
    with pytest.raises(IncompatibleAnalyticalBasisError):
        h._converters_energy_resolve_gas_reference_label(Q_(1,'Nm3').units,state)
    same=GasReferenceConditions.from_standard('din0',compressibility_factor=D(1))
    assert h._converters_energy_resolve_gas_reference_label(Q_(1,'Nm3').units,same)=='din0'


@pytest.mark.parametrize('unit,state,error', [('m^3',None,MissingReferenceConditionsError),
    ('m^3','',ValueError),('m^3',1,ValueError),('kg','iso15',pint.DimensionalityError),
    ('Nm3','iso15',IncompatibleAnalyticalBasisError)])
def test_volume_label_validation_cannot_assume_a_gas_state(unit,state,error):
    with pytest.raises(error): h._converters_energy_resolve_gas_reference_label(Q_(1,unit).units,state)
