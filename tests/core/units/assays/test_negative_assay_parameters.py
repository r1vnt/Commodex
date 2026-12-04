"""Negative material properties cannot become positive conversion factors."""
import pytest
from tests.core.units.assays.test_nonfinite_defence import cases,invalid_parameter_call


SIGNED_FIELDS={'api_gravity','reference_temp_c','freezing_point_c','softening_point_c',
               'carbon_intensity_kg_co2e_per_kg','carbon_intensity_g_co2e_per_mj'}
NEGATIVE_CASES=[case for case in cases() if case.values[3] not in SIGNED_FIELDS]


@pytest.mark.parametrize('cls,args,kwargs,field',NEGATIVE_CASES)
@pytest.mark.parametrize('public',[True,False],ids=['public','local-physical-validator'])
def test_negative_mass_grade_density_heat_and_recovery_parameters_are_rejected(cls,args,kwargs,field,public):
    initializer=cls.__init__ if public else cls.__init__.__wrapped__
    bound=invalid_parameter_call(cls,initializer,args,kwargs,field,-1)
    with pytest.raises(ValueError): initializer(*bound.args,**bound.kwargs)
