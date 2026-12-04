"""Gas reference parity and incomplete-assay boundary contracts."""
import math
from decimal import Decimal
import pytest
from commodex.core.units.registry import ureg
from commodex.core.units.assays.energy.natural_gas import GasAssay

Q = ureg.Quantity


def test_gas_missing_measurements_classification_and_subclass_factory():
    unknown = GasAssay(gcv_btu_per_scf=1000)
    assert unknown.wobbe_index_btu_per_scf is None
    assert unknown.net_wobbe_index_mj_per_sm3 is None
    assert unknown.is_h_gas is None and unknown.gas_group is None
    assert unknown.ncv_mj_per_nm3 < unknown.gcv_mj_per_nm3
    assert hash(unknown) == hash(GasAssay(gcv_btu_per_scf=1000))
    for wobbe, group in ((40, 'L-Gas'), (50, 'H-Gas')):
        assay = GasAssay(gcv_btu_per_scf=1000, wobbe_index=wobbe)
        assert assay.gas_group == group
        assert assay.wobbe_index_btu_per_scf > 0
    with pytest.raises(ValueError):
        GasAssay(gcv_btu_per_scf=1000, wobbe_index=0)
    with pytest.raises(ValueError):
        GasAssay()
    class DerivedGas(GasAssay):
        pass
    methane = DerivedGas.from_composition({'CH4': 1})
    assert isinstance(methane, DerivedGas)
    assert hash(methane) == hash(DerivedGas.from_composition({'CH4': 1}))
    assert methane.blend_with(unknown, self_volume_fraction=.5).molar_composition is None
    assert methane.blend_with(unknown, self_volume_fraction=.5).relative_density is None
    mixed = methane.blend_with(GasAssay.from_composition({'C2H6': 1}), self_volume_fraction=.25)
    assert mixed.molar_composition == {'CH4': .25, 'C2H6': .75}
    explicit = GasAssay(gcv_btu_per_scf=1000, relative_density=.6, wobbe_index=50)
    assert explicit.wobbe_index_mj_per_sm3 == 50
    with pytest.raises(ValueError):
        unknown._resolve_basis_ratio('bad')
    with pytest.raises(TypeError):
        unknown.z_factor(Q(1, 'bar'), Q(300, 'K'), return_result=1)


def test_lng_legacy_parity_and_explicit_input_domains():
    gas = GasAssay(gcv_btu_per_scf=1000, relative_density=.6)
    unknown = GasAssay(gcv_btu_per_scf=1000)
    for method, value in (('lng_liquid_to_energy', Q(10, 'm^3')),
                          ('energy_to_lng_liquid', Q(10, 'MMBtu_it')),
                          ('lng_liquid_to_gas_volume', Q(10, 'm^3'))):
        for assay, kwargs in ((unknown, {}), (gas, {}), (gas, {'liquid_density_kg_m3': 0})):
            with pytest.raises(ValueError):
                getattr(assay, method)(value, **kwargs)
        with pytest.raises(ValueError):
            getattr(gas, method)(-value, liquid_density_kg_m3=450)
    with pytest.raises(ValueError):
        gas.lng_liquid_to_gas_volume(Q(10, 'm^3'), liquid_density_kg_m3=450, target_standard='bad')
    for basis in ('gcv', 'ncv'):
        energy = gas.lng_mass_to_energy(Q(Decimal(10), 'tonne'), basis=basis)
        assert gas.energy_to_lng_mass(energy, basis=basis).magnitude == pytest.approx(Decimal(10))
        energy = gas.lng_liquid_to_energy(Q(10, 'm^3'), liquid_density_kg_m3=450, basis=basis)
        assert gas.energy_to_lng_liquid(energy, liquid_density_kg_m3=450, basis=basis).magnitude == pytest.approx(10)
    for method, value in (('lng_mass_to_energy', Q(1, 'tonne')), ('energy_to_lng_mass', Q(1, 'MMBtu_it'))):
        with pytest.raises(TypeError):
            getattr(gas, method)(1)
        with pytest.raises(ValueError):
            getattr(unknown, method)(value)
