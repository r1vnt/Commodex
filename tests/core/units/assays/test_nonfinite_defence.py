"""Test both the public assay boundary and its local numerical validators.

The undecorated initializer is exercised deliberately: shared input validation
and class-local physical validation are independent defensive layers.
"""
import commodex.core.units.standards as _domain_standards
import inspect
import pytest
import commodex.core.units as u


FINITE_FIELDS = {
    'CrudeAssay':'api_gravity specific_gravity density_kg_per_m3 bbl_per_mt',
    'GasAssay':'gcv_btu_per_scf ncv_btu_per_scf gcv_mj_per_sm3 gcv_mj_per_nm3 ncv_to_gcv_ratio relative_density wobbe_index',
    'CoalAssay':'nar_kcal_per_kg gar_kcal_per_kg gad_kcal_per_kg gar_btu_per_lb total_moisture_pct inherent_moisture_pct hydrogen_ar_pct ash_pct sulfur_pct',
    'BiomassAssay':'lhv_gj_per_mt_ar hhv_gj_per_mt_ar hhv_gj_per_mt_db moisture_pct bulk_density_kg_per_m3 hydrogen_db_pct ash_db_pct chlorine_db_pct',
    'PetcokeAssay':'lhv_kcal_per_kg_ar hhv_kcal_per_kg_ar moisture_pct sulphur_db_pct volatile_matter_db_pct ash_db_pct hgi bulk_density_kg_per_m3',
    'CleanFuelAssay':'lhv_mj_per_kg hhv_mj_per_kg density_kg_per_nm3 liquid_density_kg_per_m3 hydrogen_mass_fraction carbon_intensity_kg_co2e_per_kg',
    'BiofuelAssay':'density_kg_per_m3 lhv_mj_per_kg hhv_mj_per_kg epa_rin_ev carbon_intensity_g_co2e_per_mj thermal_expansion_coeff_per_c red_energy_multiplier',
    'NGLAssay':'specific_gravity_60f hhv_btu_per_gal lhv_btu_per_gal gas_equivalent_scf_per_gal molecular_weight_g_per_mol vapor_pressure_psia_100f thermal_expansion_coeff_per_c refrigerated_density_kg_per_m3',
    'UraniumAssay':'product_u235_pct feed_u235_pct tails_u235_pct conversion_loss_pct',
    'OreAssay':'grade_pct moisture_pct payable_factor min_deduction_pct bulk_density_wmt_per_m3',
    'BatteryMaterialAssay':'active_metal_pct moisture_pct purity_pct lce_factor_per_dmt default_recovery_rate',
    'BullionAssay':'fineness payable_factor standard_bar_mass_ozt',
    'FerroalloyAssay':'primary_element_pct basis_grade_pct carbon_pct bulk_density_kg_per_m3',
    'MetalAlloyAssay':'solid_density_kg_per_m3 remelt_yield_pct nominal_piece_mass_kg',
    'ChemicalAssay':'molecular_weight_g_per_mol concentration_pct density_kg_per_m3 reference_temp_c',
    'PetrochemAssay':'molecular_weight_g_per_mol density_kg_per_m3 reference_temp_c purity_pct thermal_expansion_coeff_per_c freezing_point_c',
    'FertilizerAssay':'n_pct p2o5_pct k2o_pct s_pct density_kg_per_m3',
    'BitumenAssay':'density_kg_per_m3 reference_temp_c thermal_expansion_coeff_per_c penetration_dmm softening_point_c sulphur_pct',
}

EXCLUSIVE_INPUTS = {
    'CrudeAssay': 'api_gravity specific_gravity density_kg_per_m3 bbl_per_mt'.split(),
    'GasAssay': 'gcv_btu_per_scf gcv_mj_per_sm3 gcv_mj_per_nm3'.split(),
    'CoalAssay': 'nar_kcal_per_kg gar_kcal_per_kg gad_kcal_per_kg gar_btu_per_lb'.split(),
    'BiomassAssay': 'lhv_gj_per_mt_ar hhv_gj_per_mt_ar hhv_gj_per_mt_db'.split(),
}


def invalid_parameter_call(cls,initializer,args,kwargs,field,value):
    instance=cls.__new__(cls)
    bound=inspect.signature(initializer).bind(instance,*args,**kwargs)
    group=EXCLUSIVE_INPUTS.get(cls.__name__,())
    if field in group:
        for name in group: bound.arguments[name]=None
    if cls.__name__=='GasAssay' and field=='ncv_to_gcv_ratio':
        bound.arguments['ncv_btu_per_scf']=None
    bound.arguments[field]=value
    return bound


def cases():
    recipes = {}
    for category in ('crude_oil','refined_products','natural_gas','coal','alternative_fuels','metals','chemicals'):
        for record in _domain_standards.reference_records(category):
            name = record.id.split('.')[0]
            if name in FINITE_FIELDS: recipes.setdefault(name,record.constructor_arguments())
    assert recipes.keys() == FINITE_FIELDS.keys()
    return [pytest.param(getattr(u,name),args,kwargs,field,id=name+'.'+field)
            for name,(args,kwargs) in recipes.items() for field in FINITE_FIELDS[name].split()]


@pytest.mark.parametrize('cls,args,kwargs,field',cases())
@pytest.mark.parametrize('value',[float('nan'),float('inf'),float('-inf')],ids=['nan','positive-infinity','negative-infinity'])
@pytest.mark.parametrize('public_boundary',[True,False],ids=['public','local-validator'])
def test_nonfinite_values_cannot_become_physical_assay_factors(cls,args,kwargs,field,value,public_boundary):
    initializer = cls.__init__ if public_boundary else cls.__init__.__wrapped__
    bound = invalid_parameter_call(cls,initializer,args,kwargs,field,value)
    with pytest.raises(ValueError): initializer(*bound.args,**bound.kwargs)
