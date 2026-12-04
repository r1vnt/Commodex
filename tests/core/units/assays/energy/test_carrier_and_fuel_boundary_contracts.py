"""Carrier recovery and declared fuel category validation."""
from dataclasses import replace
from decimal import Decimal as D
from unittest.mock import patch, PropertyMock
import pytest
from commodex.core.units.registry import ureg
from commodex.core.units.assays.energy.hydrogen import HydrogenAssay, HydrogenCarrierAssay
from commodex.core.units.assays.energy.synthetic_fuels import SyntheticFuelAssay, MethanolFuelAssay
from commodex.core.units.assays.energy.waste_fuels import WasteDerivedFuelAssay, BiogasAssay
from commodex.core.units.composition import GasComposition
from tests.core.units.test_sector_specifications import examples, gas_inputs

Q = ureg.Quantity


def specimen(cls):
    return next(item for item in examples() if type(item) is cls)


def test_hydrogen_specific_properties_and_missing_quantity_domains():
    assay = HydrogenAssay.gaseous_h2_ntp()
    assert assay.lhv_kwh_per_kg_h2 * 3.6 == pytest.approx(119.96)
    assert assay.hhv_kwh_per_kg_h2 * 3.6 == pytest.approx(141.88)
    assert assay.lhv_mmbtu_per_kg_h2 * 1055.05585262 == pytest.approx(119.96)
    assert assay.hhv_mmbtu_per_kg_h2 * 1055.05585262 == pytest.approx(141.88)
    assert assay.h2_kg_per_m3 == pytest.approx(.08988)
    for method in ('h2_mass_to_nm3', 'nm3_to_h2_mass'):
        with pytest.raises(TypeError):
            getattr(assay, method)(None)
    with pytest.raises(ValueError):
        assay.h2_to_carrier_mass(Q(1, 'kg'), cracking_efficiency=0)
    with pytest.raises(ValueError):
        assay.blend_with(replace(assay, h2_mass_fraction=.9), self_h2_mass_fraction=.5)


def test_carrier_and_fuel_categories_and_energy():
    carrier = specimen(HydrogenCarrierAssay)
    for kwargs, error in (({'carrier': 'bad'}, ValueError), ({'hydrogen_heat_content': None}, TypeError)):
        with pytest.raises(error):
            replace(carrier, **kwargs)
    with pytest.raises(ValueError):
        replace(carrier, cracking_recovery_fraction=0).carrier_required(Q(1, 'kg'))
    with pytest.raises(ValueError):
        carrier.combustion_energy(Q(1, 'kg'))
    for cls, kwargs in ((SyntheticFuelAssay, {'fuel': 'bad'}), (MethanolFuelAssay, {'solute_formula': 'H2O'}),
                        (WasteDerivedFuelAssay, {'fuel': 'bad'})):
        model = specimen(cls)
        with pytest.raises(ValueError):
            replace(model, **kwargs)
        assert model.fuel_energy(Q(D(1), 'kg'), target_unit='MJ').magnitude == 20


def test_biogas_purity_paths_and_upgraded_volume():
    with pytest.raises(ValueError):
        BiogasAssay(name='no methane', **gas_inputs('N2'))
    pure = specimen(BiogasAssay)
    conditions = dict(methane_recovery_fraction=D('.9'), target_methane_fraction=D(1),
                      target_reference=pure.reference, target_backend=pure.backend)
    upgraded = pure.upgraded_volume(Q(D(10), 'm^3'), **conditions)
    assert upgraded.magnitude == pytest.approx(D(9))
    with pytest.raises(ValueError):
        pure.upgrade(Q(D(10), 'm^3'), **(conditions | {'target_methane_fraction': D('.9')}))
    impure = replace(pure, gas_composition=GasComposition({'CH4': D('.6'), 'CO2': D('.4')}), density=None)
    upgraded = impure.upgraded_volume(Q(D(10), 'm^3'), **(conditions | {'target_methane_fraction': D('.9')}))
    assert upgraded.magnitude > 0


def test_biogas_rejects_inconsistent_component_mass_data():
    """A faulty molar-mass provider must not create product mass from nothing."""
    pure = specimen(BiogasAssay)
    conditions = dict(methane_recovery_fraction=1, target_methane_fraction=1,
                      target_reference=pure.reference, target_backend=pure.backend)
    with patch.object(GasComposition, 'molar_mass', new_callable=PropertyMock,
                      side_effect=[Q(D('.016'), 'kg/mol'), Q(D('.032'), 'kg/mol'), Q(D('.018'), 'kg/mol')]):
        with pytest.raises(ArithmeticError, match='negative offgas'):
            pure.upgrade(Q(D(10), 'm^3'), **conditions)
