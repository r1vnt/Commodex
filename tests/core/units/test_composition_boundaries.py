"""Composition closure, basis metadata and physical-property domain contracts."""
import commodex.core.units.composition as _domain_composition
from dataclasses import replace
from decimal import Decimal as D
import pint
import pytest
import commodex.core.units as u
from commodex.core.units import composition as c


def composition():
    return _domain_composition.MaterialComposition({'Cu':D('.4')},moisture_fraction=D('.1'),ash_fraction=D('.1'),impurities={'S':D('.02')})


@pytest.mark.parametrize('changes,error', [
    ({'basis':'unknown'},ValueError),({'components':[]},TypeError),({'impurities':[]},TypeError),
    ({'components':{'Cu':D('.1'),' Cu ':D('.1')}},ValueError),
    ({'impurities':{'S':D('.1'),' S ':D('.1')}},ValueError),
    ({'impurities':{'Cu':D('.1')}},ValueError),({'components':{'Cu':D(1)}},ValueError),
])
def test_compositions_reject_invalid_basis_shapes_duplicates_and_overclosure(changes,error):
    with pytest.raises(error): replace(composition(),**changes)


def test_basis_projection_requires_explicit_moisture_and_ash_metadata():
    model = composition()
    assert hash(model) == hash(composition())
    assert model.total_component_fraction == D('.4') and model.total_impurity_fraction == D('.02')
    assert model.component_fraction('S') == D('.02')
    with pytest.raises(KeyError): model.component_fraction('unknown')
    missing = replace(model,moisture_fraction=None,ash_fraction=None)
    with pytest.raises(ValueError): missing.dry_mass_fraction
    with pytest.raises(ValueError): missing._dry_ash_fraction()
    with pytest.raises(ValueError): missing.to_basis('AR')
    with pytest.raises(ValueError): missing.to_basis('DAF')
    with pytest.raises(ValueError): replace(model,basis='AR',moisture_fraction=None)._dry_ash_fraction()
    with pytest.raises(ValueError): replace(model,basis='AR',moisture_fraction=None).to_basis('DB')
    molar = replace(model,basis='molar')
    assert molar.to_basis('molar') is molar
    with pytest.raises(ValueError): molar.to_basis('DB')
    with pytest.raises(ValueError): molar._dry_ash_fraction()
    assert model.to_basis('DB') is model
    assert replace(model,basis='AR').to_basis('AR') == replace(model,basis='AR')
    assert replace(model,basis='AR')._dry_ash_fraction(override_moisture=D('.2'),override_ash=D('.1')) == D('.125')
    for method in ('wet_to_dry_mass','dry_to_wet_mass'):
        with pytest.raises(ValueError): getattr(missing,method)(u.Q_(1,'kg'))
    with pytest.raises(ValueError): missing.mass_at_moisture(u.Q_(1,'kg'),D('.2'))
    assert model.mass_at_moisture(u.Q_(D(100),'kg'),D('.2'),source_moisture_fraction=D('.2')).magnitude == 100


def test_component_extraction_and_inverse_reject_contradictory_mass_bases():
    model = composition()
    with pytest.raises(ValueError): replace(model,basis='molar').contained_mass(u.Q_(1,'kg'),'Cu')
    with pytest.raises(ValueError): replace(model,basis='molar').required_mass_for_contained(u.Q_(1,'kg'),'Cu')
    for unit in ('contained_metal_tonne','payable_metal_tonne'):
        with pytest.raises(ValueError): model.contained_mass(u.Q_(1,unit),'Cu')
    with pytest.raises(ValueError): model.contained_mass(u.Q_(1,'wmt'),'Cu',input_basis='dry')
    with pytest.raises(ValueError): model.contained_mass(u.Q_(1,'dmt'),'Cu',input_basis='as_received')
    with pytest.raises(ValueError): model.contained_mass(u.Q_(1,'kg'),'Cu',target_unit='wmt')
    with pytest.raises(ValueError): model.required_mass_for_contained(u.Q_(1,'wmt'),'Cu')
    with pytest.raises(ValueError): replace(model,components={'Cu':D(0)}).required_mass_for_contained(u.Q_(1,'kg'),'Cu')
    required = model.required_mass_for_contained(u.Q_(D(4),'kg'),'Cu',output_basis='dry',target_unit='kg')
    assert required.magnitude == 10


def test_composition_blending_requires_compatible_bases_and_nonnegative_amount_weights():
    model = composition()
    with pytest.raises(TypeError): model.blend_with(None,self_weight=.5)
    with pytest.raises(ValueError): model.blend_with(model,self_weight=-1,other_weight=1)
    with pytest.raises(ValueError): model.blend_with(model,self_weight=0,other_weight=0)
    with pytest.raises(ValueError): model.blend_with(replace(model,basis='molar'),self_weight=.5)
    with pytest.raises(ValueError): model.blend_with(model,self_weight=.5,weight_basis='volume')
    with pytest.raises(ValueError): model.blend_with(replace(model,moisture_fraction=None),self_weight=.5,weight_basis='AR')
    aligned = model.blend_with(model.to_basis('AR'),self_weight=2,other_weight=3)
    assert aligned.component_fraction('Cu') == D('.4')
    assert model.blend_with(replace(model,moisture_fraction=None,ash_fraction=None),self_weight=.5).moisture_fraction is None


def properties():
    return c.MaterialProperties(density=u.Q_(D(1000),'kg/m^3'),molar_mass=u.Q_(D(50),'g/mol'),purity=D('.8'),
                                moisture=D('.1'),viscosity=u.Q_(D(2),'cP'))


def test_property_bundles_require_consistent_density_porosity_and_explicit_metadata():
    model = properties()
    assert model.effective_bulk_density is None and model.implied_porosity is None
    derived = replace(model,porosity=D('.2'))
    assert derived.effective_bulk_density.magnitude == 800
    recovered = replace(derived,density=None,bulk_density=u.Q_(800,'kg/m^3'))
    assert recovered.effective_true_density.to('kg/m^3').magnitude == 1000
    assert replace(model,bulk_density=u.Q_(800,'kg/m^3')).implied_porosity == D('.2')
    with pytest.raises(ValueError): replace(model,bulk_density=u.Q_(1100,'kg/m^3'))
    with pytest.raises(ValueError): replace(model,bulk_density=u.Q_(900,'kg/m^3'),porosity=D('.2'))
    with pytest.raises(ValueError): model.volume_to_mass(u.Q_(1,'m^3'),use_bulk=True)
    for method,args in [('volume_to_mass',(u.Q_(1,'m^3'),)),('mass_to_volume',(u.Q_(1,'kg'),)),
        ('gross_to_pure',(u.Q_(1,'kg'),)),('pure_to_gross',(u.Q_(1,'kg'),)),('wet_to_dry',(u.Q_(1,'kg'),)),
        ('dry_to_wet',(u.Q_(1,'kg'),)),('mass_at_moisture',(u.Q_(1,'kg'),D('.2'))),
        ('mass_to_moles',(u.Q_(1,'kg'),)),('moles_to_mass',(u.Q_(1,'mol'),)),('kinematic_viscosity',())]:
        with pytest.raises(ValueError): getattr(c.MaterialProperties(),method)(*args)


@pytest.mark.parametrize('method,quantity,options,error', [
    ('volume_to_mass',1,{},TypeError),('volume_to_mass',u.Q_(1,'kg'),{},pint.DimensionalityError),
    ('volume_to_mass',u.Q_(-1,'m^3'),{},ValueError),('mass_to_volume',u.Q_(1,'kg'),{'target_unit':'kg'},pint.DimensionalityError),
    ('gross_to_pure',1,{},TypeError),('pure_to_gross',1,{},TypeError),
    ('gross_to_pure',u.Q_(-1,'kg'),{},ValueError),('pure_to_gross',u.Q_(-1,'kg'),{},ValueError),
    ('mass_to_moles',u.Q_(1,'kg'),{'target_unit':'kg'},pint.DimensionalityError),
    ('moles_to_mass',1,{},TypeError),('moles_to_mass',u.Q_(1,'kg'),{},pint.DimensionalityError),
    ('moles_to_mass',u.Q_(-1,'mol'),{},ValueError),('kinematic_viscosity','kg',{},pint.DimensionalityError),
])
def test_physical_property_methods_enforce_input_domains(method,quantity,options,error):
    with pytest.raises(error): getattr(properties(),method)(quantity,**options)


def test_active_molar_conversions_require_purity_and_preserve_mass():
    model = properties()
    assert model.mass_to_moles(u.Q_(D(1),'kg'),active_only=True).magnitude == 16
    assert model.moles_to_mass(u.Q_(D(16),'mol'),active_only=True).magnitude == 1
    for method,unit in [('mass_to_moles','kg'),('moles_to_mass','mol')]:
        with pytest.raises(ValueError): getattr(replace(model,purity=None),method)(u.Q_(1,unit),active_only=True)
