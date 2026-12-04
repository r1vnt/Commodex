"""Solute conservation, measured molarity and explicit legacy adapter contracts."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
from commodex.core.units import Q_, ureg, HeatContentAssay
from commodex.core.units.assays.industrial.chemicals import ChemicalSolutionAssay, ChemicalAssay, dilution_addition


def solution(**changes):
    recipe=dict(name='measured NaOH solution',solute_formula='NaOH',active_mass_fraction=D('.5'),
                solute_molar_mass=Q_(D(40),'g/mol'),density=Q_(D(1250),'kg/m^3'),
                reference_temperature=Q_(D(20),'degC'))
    recipe.update(changes)
    return ChemicalSolutionAssay(**recipe)


@pytest.mark.parametrize('number',[D(10),10.0])
def test_solution_mass_moles_molarity_and_dilution_conserve_active_solute(number):
    model=solution()
    amount=Q_(number,'kg')
    assert float(model.active_mass(amount).magnitude)==5
    assert float(model.solution_mass(Q_(number,'kg')).magnitude)==20
    assert float(model.active_to_moles(amount).magnitude)==250
    assert float(model.moles_to_active(Q_(number,'mol')).magnitude)==pytest.approx(.4)
    assert float(model.solution_to_moles(amount).magnitude)==125
    assert float(model.molarity.magnitude)==pytest.approx(15.625)
    added=model.diluent_required(amount,target_fraction=D('.2'))
    diluted=model.diluted_mass(amount,target_fraction=D('.2'))
    assert float(added.magnitude)==15
    assert float(diluted.magnitude)==25
    assert float(diluted.magnitude)*.2==float(amount.magnitude)*.5
    with ureg.context(model.as_context(name='measured solution context')):
        assert float(amount.to('mol').magnitude)==125


@pytest.mark.parametrize('source,target,diluent,expected', [
    (D('.5'),D('.5'),D(0),D(0)),
    (D('.5'),D('.2'),D(0),D(15)),
    (D('.2'),D('.5'),D('.8'),D(10)),
])
def test_dilution_and_enrichment_obey_independent_binary_mixing_equation(source,target,diluent,expected):
    assert dilution_addition(Q_(D(10),'kg'),source,target,diluent).magnitude == expected
    assert (D(10)*source+expected*diluent)/(D(10)+expected)==target


@pytest.mark.parametrize('source,target,diluent', [('.5','0','0'),('.5','.8','0'),('.5','.1','.2'),
                                                   ('-.1','.2','0'),('.5','1.1','0'),('.5','.2','-1')])
def test_impossible_binary_mixture_targets_are_rejected(source,target,diluent):
    with pytest.raises(ValueError):
        dilution_addition(Q_(D(10),'kg'),D(source),D(target),D(diluent))


def test_measured_solution_adapters_preserve_purity_density_molar_mass_and_temperature():
    model=solution()
    chemical=model.to_chemical_assay()
    assert chemical.concentration_pct==50 and chemical.density_kg_per_m3==1250
    assert chemical.molecular_weight_g_per_mol==40 and chemical.reference_temp_c==20
    restored=ChemicalSolutionAssay.from_chemical_assay(chemical)
    assert restored.active_mass_fraction==D('.5')
    assert restored.molar_mass==Q_(D(40),'g/mol')
    petrochem=model.to_petrochem_assay()
    assert petrochem.purity_pct==50 and petrochem.reference_temp_c==20
    with pytest.raises(TypeError): ChemicalSolutionAssay.from_chemical_assay(object())


@pytest.mark.parametrize('changes',[{'density':None},{'reference_temperature':None}])
def test_legacy_adapters_require_both_density_and_temperature(changes):
    model=solution(**changes)
    for method in (model.to_chemical_assay,model.to_petrochem_assay):
        with pytest.raises(ValueError,match='density and reference temperature'):
            method()


def test_formula_derived_molar_mass_and_heat_content_solution_basis():
    model=solution(solute_molar_mass=None)
    assert float(model.molar_mass.to('g/mol').magnitude)==pytest.approx(39.997,abs=.01)
    with pytest.raises(ValueError,match='density'):
        solution(density=None).molarity
    heat=HeatContentAssay(gcv=Q_(D(20),'MJ/kg'),ncv=Q_(D(18),'MJ/kg'))
    adapted=solution(heat_content=heat).as_heat_content()
    assert adapted.molar_mass.to('kg/mol').magnitude==D('.08')
    declared=replace(heat,molar_mass=Q_(D('.1'),'kg/mol'))
    assert solution(heat_content=declared).as_heat_content().molar_mass==declared.molar_mass


@pytest.mark.parametrize('changes',[{'active_mass_fraction':0},{'active_mass_fraction':-1},
                                    {'active_mass_fraction':D('1.01')},{'solute_formula':'not-an-element'},
                                    {'solute_molar_mass':Q_(-1,'g/mol')}])
def test_invalid_solution_assays_fail_before_calculations(changes):
    with pytest.raises(ValueError): solution(**changes)
