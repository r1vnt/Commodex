"""Independent mass, volume, purity, moisture and FX price-denominator arithmetic."""
from dataclasses import replace
from decimal import Decimal as D
import math
import pint
import pytest
from commodex.core.units import Q_, composition as c
from commodex.core.units.exceptions import MissingFXRateError


def properties():
    return c.MaterialProperties(density=Q_(D(800),'kg/m^3'),bulk_density=Q_(D(400),'kg/m^3'),
        molar_mass=Q_(D('.02'),'kg/mol'),viscosity=Q_(D(10),'cSt'),moisture=D('.2'),purity=D('.8'))


@pytest.mark.parametrize('source,target,options,expected', [
    ('USD/kg','USD/m^3',{},D(80000)),
    ('USD/m^3','USD/kg',{},D('.125')),
    ('USD/kg','USD/mol',{},D(2)),
    ('USD/wmt','USD/dmt',{},D(125)),
    ('USD/dmt','USD/wmt',{},D(80)),
    ('USD/wmt','USD/m^3',{},D(80)),
    ('USD/m^3','USD/wmt',{},D(125)),
    ('USD/wmt','EUR/m^3',{'rates':{'USD':1,'EUR':D('.8')}},D(64)),
    ('USD/kg','USD/m^3',{'use_bulk_density':True},D(40000)),
    ('USD/kg',None,{'from_purity_basis':'gross','to_purity_basis':'pure'},D(125)),
    ('USD/kg',None,{'from_purity_basis':'pure','to_purity_basis':'gross'},D(80)),
    ('USD/kg',None,{'from_moisture_basis':'wet','to_moisture_basis':'dry'},D(125)),
    ('USD/kg',None,{'from_moisture_basis':'dry','to_moisture_basis':'wet'},D(80)),
])
@pytest.mark.parametrize('number',[D(100),100.0])
def test_material_price_normalization_preserves_notional_and_numeric_type(source,target,options,expected,number):
    result=properties().normalize_price(Q_(number,source),target,**options)
    assert float(result.magnitude) == pytest.approx(float(expected),rel=2e-13)
    assert isinstance(result.magnitude,type(number))


@pytest.mark.parametrize('source,target,options,error', [
    (1,None,{},TypeError),
    ('USD/kg',None,{'from_purity_basis':'unknown'},ValueError),
    ('USD/kg',None,{'to_purity_basis':'unknown'},ValueError),
    ('USD/kg',None,{'from_moisture_basis':'unknown'},ValueError),
    ('USD/kg',None,{'to_moisture_basis':'unknown'},ValueError),
    ('USD/wmt',None,{'from_moisture_basis':'dry'},ValueError),
    ('USD/kg','USD/dmt',{'to_moisture_basis':'wet'},ValueError),
    ('USD/kg','EUR/kg',{},MissingFXRateError),
])
def test_price_routes_reject_invalid_or_contradictory_metadata(source,target,options,error):
    price=source if source==1 else Q_(D(100),source)
    with pytest.raises(error):
        properties().normalize_price(price,target,**options)


@pytest.mark.parametrize('missing,options', [
    ('purity',{'from_purity_basis':'gross','to_purity_basis':'pure'}),
    ('moisture',{'from_moisture_basis':'wet','to_moisture_basis':'dry'}),
])
def test_price_basis_conversion_requires_measured_property(missing,options):
    with pytest.raises(ValueError,match=missing):
        replace(properties(),**{missing:None}).normalize_price(Q_(D(100),'USD/kg'),**options)


def test_dynamic_and_kinematic_viscosity_preserve_density_equation():
    model=properties()
    assert float(model.dynamic_viscosity('cP').magnitude)==pytest.approx(8)
    assert model.kinematic_viscosity('cSt').magnitude==10
    dynamic=replace(model,viscosity=Q_(D(50),'cP'))
    assert dynamic.dynamic_viscosity('cP').magnitude==50
    assert float(dynamic.kinematic_viscosity('cSt').magnitude)==pytest.approx(62.5)
    with pytest.raises(pint.DimensionalityError): model.dynamic_viscosity('kg')
    with pytest.raises(ValueError): replace(model,viscosity=None).dynamic_viscosity()


def test_property_blending_uses_harmonic_density_and_arithmetic_mass_fractions():
    first=replace(properties(),density=Q_(D(1000),'kg/m^3'),bulk_density=None,
                  moisture=D('.1'),purity=D('.8'),viscosity=Q_(D(10),'cP'))
    second=replace(first,density=Q_(D(2000),'kg/m^3'),molar_mass=Q_(D('.04'),'kg/mol'),
                   moisture=D('.3'),purity=D('.6'),viscosity=Q_(D(20),'cP'))
    result=first.blend_with(second,self_mass_fraction=D('.5'))
    assert float(result.density.magnitude)==pytest.approx(1/(.5/1000+.5/2000))
    assert float(result.molar_mass.magnitude)==pytest.approx(1/(.5/.02+.5/.04))
    assert result.moisture==D('.2') and result.purity==D('.7')
    # Both streams have the same kinematic viscosity, so its blend is unchanged.
    assert float(result.kinematic_viscosity('cSt').magnitude)==pytest.approx(10)
    porosity=c.MaterialProperties(porosity=D('.2')).blend_with(c.MaterialProperties(porosity=D('.4')),self_mass_fraction=D('.5'))
    assert porosity.porosity==D('.3') and porosity.density is None


def test_unavailable_density_or_refutas_domain_never_fabricates_viscosity():
    missing=c.MaterialProperties(viscosity=Q_(D(10),'cP'))
    assert missing.blend_with(missing,self_mass_fraction=D('.5')).viscosity is None
    outside=c.MaterialProperties(viscosity=Q_(D('.1'),'cSt'))
    assert outside.blend_with(outside,self_mass_fraction=D('.5')).viscosity is None
    for invalid in (0,-1,math.inf,math.nan):
        with pytest.raises(ValueError): c._materials_refutas_vbn(invalid)


@pytest.mark.parametrize('quantity,error',[(1,TypeError),(Q_(-1,'kg'),ValueError),(Q_(1,'m'),pint.DimensionalityError)])
def test_mass_scaling_helpers_reject_nonmass_and_negative_inputs(quantity,error):
    with pytest.raises(error): c._materials_mass_in_kg(quantity)


def test_mass_scaling_helpers_preserve_explicit_semantic_basis_and_numeric_priority():
    mass,tags=c._materials_mass_in_kg(Q_(D(2),'dmt'))
    assert mass==2000 and tags=={'dry'}
    with pytest.raises(pint.DimensionalityError): c._materials_kg_to_target(D(1),Q_(1,'m').units)
    assert isinstance(c._materials_preserve_numeric_type(D(1),2),D)
    assert isinstance(c._materials_preserve_numeric_type(D(1),2.0),float)
    assert isinstance(c._materials_preserve_numeric_type(D(1),2.0,D(2)),D)
