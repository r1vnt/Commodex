"""Derived gas reference metadata must agree with the explicit physical state."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
from commodex.core.units import Q_
from commodex.core.units.assays.industrial.industrial_gases import IndustrialGasAssay
from commodex.core.units.assays.agriculture.softs import SoftsAssay
from tests.core.units._family_contracts import specimens


@pytest.mark.parametrize('assay',[x for x in specimens() if isinstance(x,IndustrialGasAssay)],ids=lambda x:type(x).__name__)
def test_gas_reference_metadata_accepts_equivalent_units_and_rejects_conflicting_states(assay):
    accepted=replace(assay,reference_temperature=assay.reference.temperature.to('degC'),
                     reference_pressure=assay.reference.absolute_pressure.to('bar'))
    assert accepted.reference_temperature==assay.reference.temperature
    with pytest.raises(ValueError,match='reference_temperature'):
        replace(assay,reference_temperature=Q_(D(500),'K'))
    with pytest.raises(ValueError,match='reference_pressure'):
        replace(assay,reference_pressure=Q_(D(1000000),'Pa'))


@pytest.mark.parametrize('field',['reference_polarisation_deg','actual_polarisation_deg'])
@pytest.mark.parametrize('value',[D('NaN'),D('Infinity'),D(-1),D(0)])
def test_sugar_polarisation_checks_also_detect_post_validation_corruption(field,value):
    assay=SoftsAssay.raw_sugar_no11()
    object.__setattr__(assay,field,value)
    with pytest.raises(ValueError): assay.polarisation_factor
