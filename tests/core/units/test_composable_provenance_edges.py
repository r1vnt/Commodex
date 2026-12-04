"""Reference conditions and classifications for composable and gas calorific records."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
from commodex.core.units import Q_, GasReferenceConditions, HeatContentAssay
from commodex.core.units import provenance as p, composition as c
from commodex.core.units.assays.base import MaterialSpec
from commodex.core.units.assays.energy.petroleum import LiquidProductSpec, LiquidState


def gas_references():
    dry=GasReferenceConditions.from_standard('iso15',compressibility_factor=D(1),water_mole_fraction=D(0))
    return dry,replace(dry,water_mole_fraction=D('.1'))


@pytest.mark.parametrize('building_block', [
    c.MaterialComposition({'Cu':D('.5')},moisture_fraction=D('.1')),
    c.MaterialProperties(density=Q_(D(1000),'kg/m^3'),moisture=D('.1')),
    c.MaterialProperties(bulk_density=Q_(D(800),'kg/m^3')),
    MaterialSpec('bare building block'),
    MaterialSpec('composed building block',properties=c.MaterialProperties(moisture=D('.1')),
                 composition=c.MaterialComposition({'Cu':D('.5')},moisture_fraction=D('.1'))),
    LiquidProductSpec('measured crude','crude',LiquidState(Q_(D(15),'degC'),Q_(D(101325),'Pa')),Q_(D(800),'kg/m^3')),
])
def test_composable_record_audit_preserves_measured_reference_information(building_block):
    info=p.inspect_assay_provenance(building_block)
    assert info.assay_id and '+sha256:' in info.assay_version
    assert info.reference_conditions.classification=='assay_dependent'
    if isinstance(building_block,c.MaterialComposition):
        assert info.reference_conditions.moisture_fraction==D('.1')
        assert info.reference_conditions.analytical_basis=='dry'
    if isinstance(building_block,LiquidProductSpec):
        assert info.reference_conditions.temperature==building_block.reference.temperature
        assert info.reference_conditions.density==building_block.reference_density
        assert info.standard=='API MPMS Ch. 11.1'


@pytest.mark.parametrize('basis',['DRY_GAS','WET_GAS'])
def test_composition_calorific_provenance_keeps_metering_z_and_heating_pair(basis):
    dry,wet=gas_references()
    heat=HeatContentAssay.from_gas_composition(c.GasComposition({'CH4':D(1)}),dry_reference=dry,wet_reference=wet,basis=basis)
    info=p.inspect_assay_provenance(heat)
    reference=dry if basis=='DRY_GAS' else wet
    assert info.reference_conditions.classification=='composition_dependent'
    assert info.reference_conditions.compressibility_factor==reference.compressibility_factor
    assert info.reference_conditions.temperature==reference.temperature
    assert info.reference_conditions.pressure==reference.absolute_pressure
    assert 'gcv' in info.reference_conditions.parameters and 'ncv' in info.reference_conditions.parameters


def test_solid_calorific_provenance_retains_moisture_and_marks_explicit_ratio_estimate():
    heat=HeatContentAssay(gcv=Q_(D(25),'MJ/kg'),ncv=Q_(D(20),'MJ/kg'),moisture_pct=10,
                         method='explicit_ratio',ncv_to_gcv_ratio=D('.8'),
                         method_source='declared ratio',name='measured fuel')
    info=p.inspect_assay_provenance(heat)
    assert info.commodity_id=='measured fuel'
    assert info.reference_conditions.moisture_fraction==D('.1')
    assert info.estimated
    assert info.standard=='declared ratio'


@pytest.mark.parametrize('changes,error', [
    ({'composition':object()},TypeError),({'dry_reference':object()},TypeError),
    ({'wet_reference':object()},TypeError),
    ({'wet_reference':None},TypeError),
    ({'basis':'AR'},ValueError),({'component_table':object()},TypeError),
])
def test_composition_calorific_factory_rejects_incompatible_types_and_bases(changes,error):
    dry,wet=gas_references()
    options=dict(composition=c.GasComposition({'CH4':D(1)}),dry_reference=dry,wet_reference=wet)
    options.update(changes)
    with pytest.raises(error): HeatContentAssay.from_gas_composition(**options)


def test_wet_composition_cannot_disagree_with_the_metering_water_fraction():
    dry,wet=gas_references()
    composition=c.GasComposition({'CH4':D('.8'),'H2O':D('.2')})
    with pytest.raises(ValueError,match='water fraction'):
        HeatContentAssay.from_gas_composition(composition,dry_reference=dry,wet_reference=wet)
    with pytest.raises(ValueError,match='explicit water'):
        HeatContentAssay.from_gas_composition(c.GasComposition({'CH4':D(1)}),dry_reference=dry,
                                            wet_reference=replace(wet,water_mole_fraction=None))
