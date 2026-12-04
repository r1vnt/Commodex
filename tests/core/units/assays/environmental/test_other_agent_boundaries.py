"""Environmental material identity and missing measurement boundaries."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from tests.core.units._family_contracts import specimens


def specimen(name):
    return next(x for x in specimens() if type(x).__name__ == name)


def test_water_requires_measurements_for_each_balance():
    water = replace(specimen('WaterAssay'), salinity_mass_fraction=None, dissolved_solids_fraction=None)
    for method, kwargs in [('salt_mass', {}), ('dissolved_solids_mass', {}), ('solvent_water_mass', {}), ('dilution_water_required', {'target_salinity': D('.01')})]:
        with pytest.raises(ValueError):
            getattr(water, method)(u.Q_(1, 'kg'), **kwargs)


def test_co2_state_and_composition_equivalence():
    gas = specimen('CarbonDioxideAssay')
    with pytest.raises(ValueError): replace(gas, state='solid')
    with pytest.raises(ValueError): replace(gas, density=None)
    assert gas.co2_mass(u.Q_(D(2), 'kg')).magnitude == 2 * gas.purity_fraction
    with pytest.raises(TypeError): gas.equivalent_volume(u.Q_(1, 'm^3'), target=object())
    with pytest.raises(u.IncompatibleCommodityError): gas.equivalent_volume(u.Q_(1, 'm^3'), target=replace(gas, purity_fraction=D('.5')))


def test_certificate_denomination_and_count_inputs():
    certificate = specimen('EnvironmentalUnitSpecification')
    assert certificate.underlying_quantity(2).magnitude == 2 * certificate.quantity_per_certificate.magnitude
    with pytest.raises(ValueError): replace(certificate, quantity_per_certificate=u.Q_(1, 'second'))
    with pytest.raises(TypeError): certificate.transfer_to(1, object())
