"""Explicit assay methods conserve amounts across their declared inverse routes."""
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from tests.core.units._family_contracts import specimens


PAIRS = [
    ('mass_to_energy','energy_to_mass','mt'),
    ('volume_to_mass','mass_to_volume','m^3'),
    ('bulk_volume_to_mass','mass_to_bulk_volume','m^3'),
    ('milk_volume_to_mass','milk_mass_to_volume','m^3'),
    ('liquid_volume_to_mass','mass_to_liquid_volume','m^3'),
    ('liquid_volume_to_energy','energy_to_liquid_volume','m^3'),
    ('gas_volume_to_mass','mass_to_gas_volume','Nm3_0C_101325kPa_dry'),
    ('whole_to_dressed','dressed_to_whole','mt'),
    ('whole_to_edible','edible_to_whole','mt'),
    ('greasy_to_clean_mass','clean_to_greasy_mass','mt'),
    ('raw_to_processed_mass','processed_to_raw_mass','mt'),
    ('paddy_to_milled_mass','milled_to_paddy_mass','mt'),
    ('seed_cotton_to_lint_mass','lint_to_seed_cotton_mass','mt'),
]


def cases():
    return [pytest.param(assay,forward,inverse,unit,id=type(assay).__name__+'.'+forward)
            for assay in specimens() for forward,inverse,unit in PAIRS
            if callable(getattr(assay,forward,None)) and callable(getattr(assay,inverse,None))]


@pytest.mark.parametrize('assay,forward,inverse,unit',cases())
@pytest.mark.parametrize('number',[2.,D(2)])
def test_inverse_assay_routes_preserve_amount_and_numeric_type(assay,forward,inverse,unit,number):
    if forward == 'gas_volume_to_mass' and hasattr(assay,'reference'):
        unit = 'm^3'  # Geometric volume at this assay's explicit metering state.
    if forward == 'bulk_volume_to_mass' and getattr(assay,'bulk_density_kg_per_m3',False) is None:
        with pytest.raises(ValueError): getattr(assay,forward)(u.Q_(number,unit))
        with pytest.raises(ValueError): getattr(assay,inverse)(u.Q_(number,'mt'))
        return
    original = u.Q_(number,unit)
    converted = getattr(assay,forward)(original)
    assert converted.magnitude > 0
    restored = getattr(assay,inverse)(converted)
    assert isinstance(restored.magnitude,type(number))
    assert float(restored.to(unit).magnitude) == pytest.approx(float(number),rel=2e-12)
