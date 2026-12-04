"""Molar, nutrient, dilution and commercial-unit conservation equations."""
from dataclasses import replace
from decimal import Decimal as D
import math
import pytest
import commodex.core.units as u


def chemical():
    return u.ChemicalAssay('NaOH solution','NaOH',40.,50.,1500.)


def petrochem():
    return u.PetrochemAssay('feed','C2H4',28.,800.,purity_pct=80.,thermal_expansion_coeff_per_c=.001)


def fertiliser():
    return u.FertilizerAssay('NPKS',20.,20.,20.,10.,1000.,True)


@pytest.mark.parametrize('factory,forward,inverse,factor', [
    (chemical,'solution_price_to_active_price','active_price_to_solution_price',2.),
    (chemical,'gal_price_to_mt_price','mt_price_to_gal_price',1000/(1500*.003785411784)),
    (chemical,'st_price_to_mt_price','mt_price_to_st_price',1/.90718474),
    (petrochem,'gal_price_to_mt_price','mt_price_to_gal_price',1000/(800*.003785411784)),
    (petrochem,'lb_price_to_mt_price','mt_price_to_lb_price',1000/.45359237),
    (fertiliser,'st_price_to_mt_price','mt_price_to_st_price',1/.90718474),
    (fertiliser,'gal_price_to_mt_price','mt_price_to_gal_price',1/.003785411784),
])
@pytest.mark.parametrize('price', [-1.,0.,100.])
def test_commercial_price_notional_and_inverse(factory,forward,inverse,factor,price):
    assay = factory()
    converted = getattr(assay,forward)(price)
    assert converted == pytest.approx(price*factor)
    assert getattr(assay,inverse)(converted) == pytest.approx(price)
    for method in (forward,inverse):
        with pytest.raises(ValueError): getattr(assay,method)(float('inf'))


@pytest.mark.parametrize('factory', [chemical,petrochem])
@pytest.mark.parametrize('number', [2.,D(2)])
@pytest.mark.parametrize('active', [True,False])
def test_moles_and_volume_accounting(factory,number,active):
    assay = factory()
    fraction = (.5 if factory is chemical else .8) if active else 1.
    mw = 40. if factory is chemical else 28.
    rho = 1500. if factory is chemical else 800.
    moles = assay.mass_to_moles(u.Q_(number,'kg'),active_only=active)
    assert float(moles.to('mol').magnitude) == pytest.approx(float(number)*fraction*1000/mw)
    assert float(assay.moles_to_mass(moles,active_only=active).to('kg').magnitude) == pytest.approx(float(number))
    mass = assay.volume_to_mass(u.Q_(number,'m^3'))
    assert float(mass.to('kg').magnitude) == pytest.approx(float(number)*rho)
    assert float(assay.mass_to_volume(mass).to('m^3').magnitude) == pytest.approx(float(number))
    for method in ('mass_to_moles','moles_to_mass','volume_to_mass','mass_to_volume'):
        with pytest.raises(TypeError): getattr(assay,method)(1)


def test_solution_dilution_and_strength_blends_conserve_active_solute():
    model = chemical()
    assert model.active_kg_per_m3 == 750
    assert model.specific_gravity == pytest.approx(1500/999.102)
    assert model.baume_degrees == pytest.approx(145-145/(1500/999.102))
    assert replace(model,density_kg_per_m3=800).baume_degrees == pytest.approx(140/(800/999.102)-130)
    assert replace(model,is_liquid=False).baume_degrees is None
    assert model.lb_per_gal == pytest.approx(1500*.003785411784/.45359237)
    assert model.volume_to_active_mass(u.Q_(2,'m^3')).to('kg').magnitude == 1500
    assert model.active_mass_to_volume(u.Q_(1500,'kg')).to('m^3').magnitude == 2
    assert model.water_required_to_dilute(u.Q_(D(100),'kg'),25).to('kg').magnitude == 100
    for target in (0,50,51):
        with pytest.raises(ValueError): model.water_required_to_dilute(u.Q_(100,'kg'),target)
        with pytest.raises(ValueError): model.dilute_to(target)
    assert model.dilute_to(25,new_density_kg_per_m3=1200).density_kg_per_m3 == 1200
    diluted = model.dilute_to(25)
    assert diluted.density_kg_per_m3 == pytest.approx(1/(.5/1500+.5/999.102))
    assert diluted.concentration_pct == 25
    blend = model.blend_with(diluted,self_mass_fraction=.4)
    assert blend.concentration_pct == 35
    assert blend.density_kg_per_m3 == pytest.approx(1/(.4/1500+.6/diluted.density_kg_per_m3))
    with pytest.raises(TypeError): model.blend_with(1,self_mass_fraction=.5)
    with pytest.raises(ValueError): model.blend_with(replace(model,formula='other'),self_mass_fraction=.5)
    with pytest.raises(ValueError): model.blend_with(replace(model,is_liquid=False),self_mass_fraction=.5)
    with pytest.raises(ValueError): model.blend_with(model,self_mass_fraction=2)


def test_petrochemical_stoichiometry_temperature_and_blending():
    first, second = petrochem(),replace(petrochem(),formula='C3H6',molecular_weight_g_per_mol=42.,density_kg_per_m3=1000.,purity_pct=90.)
    product = first.stoichiometric_product_mass(u.Q_(D(1000),'kg'),second,molar_ratio=2,yield_efficiency=.75)
    assert float(product.to('kg').magnitude) == pytest.approx(1000*.8/28*2*.75*42/.9)
    assert float(second.stoichiometric_feedstock_mass(product,first,molar_ratio=.5,yield_efficiency=.75).to('kg').magnitude) == pytest.approx(1000)
    for method in ('stoichiometric_product_mass','stoichiometric_feedstock_mass'):
        with pytest.raises(TypeError): getattr(first,method)(u.Q_(1,'kg'),None)
        with pytest.raises(ValueError): getattr(first,method)(u.Q_(1,'kg'),second,molar_ratio=0)
        with pytest.raises(ValueError): getattr(first,method)(u.Q_(1,'kg'),second,yield_efficiency=0)
    assert first.specific_gravity == pytest.approx(800/999.102)
    assert first.bbl_per_mt == pytest.approx(first.gal_per_mt/42)
    assert first.lb_per_gal == pytest.approx(800*.003785411784/.45359237)
    for temperature in (25.,u.Q_(25,'degC')):
        factor = math.exp(-.01008)
        assert first.volume_correction_factor(temperature,ref_temp_c=15) == pytest.approx(factor)
        assert first.density_at_temp(temperature) == pytest.approx(800*factor)
        assert float(first.observed_volume_to_mass(u.Q_(D(1),'m^3'),temperature).to('kg').magnitude) == pytest.approx(800*factor)
    with pytest.raises(TypeError): first.observed_volume_to_mass(1,25)
    with pytest.raises(ValueError): first.volume_correction_factor(float('inf'))
    missing = replace(first,thermal_expansion_coeff_per_c=None)
    with pytest.raises(ValueError): missing.volume_correction_factor(20)
    blend = first.blend_with(second,self_volume_fraction=.25)
    assert blend.density_kg_per_m3 == 950
    assert blend.purity_pct == pytest.approx((200*80+750*90)/950)
    assert first.blend_with(missing,self_volume_fraction=.5).thermal_expansion_coeff_per_c is None
    with pytest.raises(TypeError): first.blend_with(None,self_volume_fraction=.5)
    with pytest.raises(ValueError): first.blend_with(second,self_volume_fraction=2)


@pytest.mark.parametrize('nutrient,fraction', [('N',.2),('P2O5',.2),('K2O',.2),('S',.1),
    ('P',.2*(2*30.973761998)/(2*30.973761998+5*15.999)),('K',.2*(2*39.0983)/(2*39.0983+15.999))])
def test_nutrient_accounting_and_quotation_denominators(nutrient,fraction):
    model = fertiliser()
    delivered = model.product_to_nutrient(u.Q_(D(1000),'kg'),nutrient)
    assert float(delivered.to('kg').magnitude) == pytest.approx(1000*fraction,rel=2e-4)
    assert float(model.nutrient_to_product(delivered,nutrient).to('kg').magnitude) == pytest.approx(1000)
    assert float(model.volume_to_nutrient(u.Q_(D(1),'m^3'),nutrient).to('kg').magnitude) == pytest.approx(1000*fraction,rel=2e-4)
    assert float(model.nutrient_to_volume(delivered,nutrient).to('m^3').magnitude) == pytest.approx(1)
    assert model.product_price_to_nutrient_price(100,nutrient) == pytest.approx(100/fraction,rel=2e-4)
    assert model.nutrient_price_to_product_price(model.product_price_to_nutrient_price(100,nutrient),nutrient) == pytest.approx(100)
    assert model.st_price_to_lb_nutrient_price(100,nutrient) == pytest.approx(100/(2000*fraction),rel=2e-4)
    assert model.st_price_to_unit_price(100,nutrient) == pytest.approx(1/fraction,rel=2e-4)
    for method in ('product_price_to_nutrient_price','nutrient_price_to_product_price','st_price_to_lb_nutrient_price','st_price_to_unit_price'):
        with pytest.raises(ValueError): getattr(model,method)(float('inf'),nutrient)


def test_fertiliser_density_absence_equivalence_and_blending():
    model = fertiliser()
    assert model.npk_grade == '20-20-20-10S'
    assert replace(model,s_pct=0).npk_grade == '20-20-20'
    assert model.elemental_p_pct > 0 and model.elemental_k_pct > 0
    assert model.lb_n_per_gal == pytest.approx(1000*.003785411784/.45359237*.2)
    assert model.stowage_factor_m3_per_mt == 1
    other = replace(model,n_pct=40.,density_kg_per_m3=2000.)
    assert model.equivalent_product_mass(u.Q_(D(100),'kg'),other,'N').to('kg').magnitude == 50
    blend = model.blend_with(other,self_mass_fraction=.5)
    assert blend.n_pct == 30 and blend.density_kg_per_m3 == pytest.approx(1/(.5/1000+.5/2000))
    missing = replace(model,density_kg_per_m3=None)
    for prop in ('gal_per_mt','lb_per_gal','lb_n_per_gal','stowage_factor_m3_per_mt'): assert getattr(missing,prop) is None
    for method,argument in [('volume_to_mass',u.Q_(1,'m^3')),('mass_to_volume',u.Q_(1,'kg')),('gal_price_to_mt_price',1),('mt_price_to_gal_price',1)]:
        with pytest.raises(ValueError): getattr(missing,method)(argument)
    assert model.blend_with(missing,self_mass_fraction=.5).density_kg_per_m3 is None
    with pytest.raises(TypeError): model.product_to_nutrient(1,'N')
    with pytest.raises(TypeError): model.volume_to_mass(1)
    with pytest.raises(TypeError): model.equivalent_product_mass(u.Q_(1,'kg'),None,'N')
    with pytest.raises(ValueError): model.product_to_nutrient(u.Q_(1,'kg'),'missing')
    with pytest.raises(ValueError): replace(model,n_pct=0).product_to_nutrient(u.Q_(1,'kg'),'N')
    with pytest.raises(TypeError): model.blend_with(None,self_mass_fraction=.5)
    with pytest.raises(ValueError): model.blend_with(replace(model,is_liquid=False),self_mass_fraction=.5)
    with pytest.raises(ValueError): model.blend_with(model,self_mass_fraction=2)


@pytest.mark.parametrize('factory,changes', [
    (chemical,{'formula':''}),(chemical,{'molecular_weight_g_per_mol':0}),(chemical,{'concentration_pct':0}),
    (chemical,{'density_kg_per_m3':299}),(chemical,{'reference_temp_c':201}),
    (petrochem,{'formula':''}),(petrochem,{'molecular_weight_g_per_mol':0}),(petrochem,{'density_kg_per_m3':299}),
    (petrochem,{'reference_temp_c':101}),(petrochem,{'purity_pct':0}),(petrochem,{'thermal_expansion_coeff_per_c':0}),
    (fertiliser,{'n_pct':-1}),(fertiliser,{'n_pct':0,'p2o5_pct':0,'k2o_pct':0,'s_pct':0}),
    (fertiliser,{'n_pct':60}),(fertiliser,{'density_kg_per_m3':299}),
])
def test_invalid_physical_and_nutrient_specifications(factory,changes):
    with pytest.raises(ValueError): replace(factory(),**changes)
