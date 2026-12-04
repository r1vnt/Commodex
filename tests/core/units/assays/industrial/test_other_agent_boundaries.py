"""Industrial process inversion and explicit state boundaries."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from commodex.core.units.composition import GasComposition
from tests.core.units._family_contracts import specimens


def s(name):
    return next(x for x in specimens() if type(x).__name__ == name)


def test_missing_construction_process_factors():
    refractory=replace(s('RefractoryMaterialAssay'),loss_on_ignition_fraction=None)
    for method in ['calcined_mass','uncalcined_mass']:
        with pytest.raises(ValueError): getattr(refractory,method)(u.Q_(1,'kg'))
    clinker=replace(s('CementClinkerAssay'),clinker_fraction=None)
    for method in ['cement_from_clinker','clinker_from_cement']:
        with pytest.raises(ValueError): getattr(clinker,method)(u.Q_(1,'kg'))
    with pytest.raises(ValueError): replace(clinker,clinker_fraction=D(0))


def test_chemical_process_invalid_products_and_zero_strength():
    solvent=s('SolventAssay')
    assert solvent.pure_solvent_mass(u.Q_(D(2),'kg')).magnitude==2*solvent.active_mass_fraction
    with pytest.raises(TypeError): type(solvent).from_petrochem_assay(object())
    sulphur=s('SulphurProductAssay')
    with pytest.raises(ValueError): replace(sulphur,state='gas')
    with pytest.raises(ValueError): sulphur.acid_equivalent(u.Q_(1,'kg'),acid_mass_fraction=0)
    with pytest.raises(ValueError): s('ChlorAlkaliAssay').co_product_mass(u.Q_(1,'kg'),product='unknown',recovery_fraction=1)
    ammonia=s('AmmoniaAssay')
    with pytest.raises(ValueError): replace(ammonia,state='unknown')
    assert ammonia.ammonia_mass(u.Q_(D(2),'kg')).magnitude==2*ammonia.active_mass_fraction
    from commodex.core.units.assays.industrial.chemicals import sg_to_brix
    with pytest.raises(u.StandardsApplicabilityError): sg_to_brix(2)


def test_industrial_process_mass_conservation_and_zero_inversion():
    mineral=s('IndustrialMineralAssay')
    component=next(iter(mineral.composition.mass_fractions))
    assert mineral.commercial_component_mass(u.Q_(D(2),'kg'),component=component).magnitude==2*mineral.composition.fraction(component)
    with pytest.raises(ValueError): s('GemstoneAssay').rough_mass(u.Q_(1,'kg'),recovery_fraction=0)
    polymer=s('RecycledPolymerAssay')
    clean=polymer.clean_mass(u.Q_(D(10),'kg'))
    pellets=polymer.pellet_mass(u.Q_(D(10),'kg'))
    assert pellets.magnitude==clean.magnitude*polymer.melt_recovery_fraction
    assert float(polymer.recycled_feed_required(pellets).magnitude)==pytest.approx(10)
    with pytest.raises(ValueError): replace(polymer,melt_recovery_fraction=0).recycled_feed_required(u.Q_(1,'kg'))


def test_local_commercial_nonfinite_and_reference_state_validation():
    fertiliser=s('FertilizerAssay')
    for method in ['product_price_to_nutrient_price','nutrient_price_to_product_price','st_price_to_lb_nutrient_price','st_price_to_unit_price']:
        # The local guards must also protect callers beneath the shared wrapper.
        with pytest.raises(ValueError): getattr(fertiliser,method).__wrapped__(fertiliser,float('inf'),'N')
    petro=s('PetrochemAssay')
    expanding=replace(petro,thermal_expansion_coeff_per_c=.001)
    with pytest.raises(ValueError): expanding.volume_correction_factor.__wrapped__(expanding,float('inf'))
    with pytest.raises(ValueError): petro.blend_with(replace(petro,reference_temp_c=petro.reference_temp_c+1),self_volume_fraction=.5)


def test_industrial_gas_and_refrigerant_contracts():
    gas=s('IndustrialGasAssay')
    with pytest.raises(TypeError): replace(gas,gas_composition=None)
    with pytest.raises(ValueError): replace(gas,density=gas.density*2)
    refrigerant=s('RefrigerantAssay')
    with pytest.raises(ValueError): replace(refrigerant,blend_mass_fractions={'R':D('.5')})
    with pytest.raises(ValueError): replace(refrigerant,component_molar_masses={})
    with pytest.raises(ValueError): refrigerant.component_mass(u.Q_(1,'kg'),component='unknown')
    component=next(iter(refrigerant.blend_mass_fractions))
    assert refrigerant.component_mass(u.Q_(D(2),'kg'),component=component).magnitude==2*refrigerant.blend_mass_fractions[component]
    with pytest.raises(ValueError): gas.as_heat_content()
    combustible=replace(gas,gas_composition=GasComposition({'CH4':D(1)}),density=None)
    heat=combustible.as_heat_content()
    assert heat.gcv.magnitude>heat.ncv.magnitude>0
    assert combustible.as_heat_content(gcv=heat.gcv,ncv=heat.ncv).gcv==heat.gcv
    from commodex.core.units.reference_conditions import GasReferenceConditions
    unusual=replace(combustible,reference=GasReferenceConditions(temperature=u.Q_(D(299),'K'),absolute_pressure=u.Q_(D(110000),'Pa')),reference_temperature=None,reference_pressure=None,density=None)
    assert unusual.as_heat_content().standard_density is None



