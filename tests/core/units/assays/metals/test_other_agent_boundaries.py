"""Measured grades, process invertibility and physical geometry boundaries."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from commodex.core.units.composition import ElementComposition
from tests.core.units._family_contracts import specimens


def s(name):
    return next(x for x in specimens() if type(x).__name__ == name)


@pytest.mark.parametrize('name,kwargs', [
    ('MultiMetalConcentrateAssay', {'composition': None}),
    ('GraphiteAssay', {'product_form': 'unknown'}),
    ('GraphiteAssay', {'composition': ElementComposition({'C': D('.1')})}),
    ('RefinedMetalAssay', {'metal': 'Fe'}),
    ('MetalScrapAssay', {'composition': None}),
    ('SteelProductAssay', {'product': 'unknown'}),
    ('DirectReducedIronAssay', {'composition': ElementComposition({'Fe': D('.1')})}),
    ('IronPelletAssay', {'product': 'unknown'}),
    ('IronPelletAssay', {'composition': None}),
    ('RareEarthAssay', {'oxide_fractions': {'Fe2O3': D('.5')}}),
    ('ExplorationBrineAssay', {'concentrations': {}}),
    ('ExplorationBrineAssay', {'extraction_recoveries': {'unknown': D('.5')}}),
])
def test_grade_identity_and_missing_measurements(name, kwargs):
    with pytest.raises(ValueError): replace(s(name), **kwargs)


def test_steel_geometry_must_be_complete_and_unambiguous():
    steel = s('SteelProductAssay')
    for kwargs in [dict(diameter=u.Q_(1,'m'), width=u.Q_(1,'m')), dict(diameter=None,width=None,thickness=None)]:
        with pytest.raises(ValueError): replace(steel, **kwargs).piece_mass(u.Q_(1,'m'))
    with pytest.raises(ValueError): replace(steel,coating_mass_per_area=None).coating_mass(u.Q_(1,'m^2'))


def test_brine_requires_known_components_and_invertible_extraction():
    brine=s('ExplorationBrineAssay')
    with pytest.raises(ValueError): brine.dissolved_mass(u.Q_(1,'m^3'), component='unknown')
    with pytest.raises(ValueError): brine.recoverable_mass(u.Q_(1,'m^3'), component='unknown')
    with pytest.raises(ValueError): brine.brine_required(u.Q_(1,'kg'), component='unknown')
    name=next(iter(brine.concentrations))
    with pytest.raises(ValueError): replace(brine,extraction_recoveries={name:D(0)}).brine_required(u.Q_(1,'kg'), component=name)
    critical=replace(s('CriticalMineralAssay'),reported_compound=None)
    with pytest.raises(ValueError): critical.reported_to_element(u.Q_(1,'kg'),element='Li')
    critical=replace(critical,composition=ElementComposition({'Li':D('.1')}))
    assert critical.purified_mass(u.Q_(D(10),'kg'),component='Li',target_fraction=D('.5'),recovery_fraction=D('.8')).magnitude == D('1.6')


def test_precious_and_rare_earth_component_balances():
    from commodex.core.units.assays.metals.concentrates import PreciousMetalConcentrateAssay
    precious=PreciousMetalConcentrateAssay(name='precious',composition=ElementComposition({'Au':D('.1')}))
    with pytest.raises(ValueError): precious.fine_troy_ounces(u.Q_(1,'kg'),component='Cu')
    assert float(precious.fine_troy_ounces(u.Q_(D(10),'kg'),component='Au').to('kg').magnitude)==pytest.approx(1)
    assert precious.assayed_masses(u.Q_(D(10),'kg'))['Au'].magnitude==1
    rare=s('RareEarthAssay'); oxide=next(iter(rare.oxide_fractions))
    assert rare.oxide_mass(u.Q_(D(10),'kg'),oxide=oxide).magnitude==10*rare.oxide_fractions[oxide]
    with pytest.raises(ValueError): rare.oxide_mass(u.Q_(1,'kg'),oxide='unknown')
    with pytest.raises(ValueError): rare.element_mass(u.Q_(1,'kg'),element='Fe')


def test_commercial_ore_and_alloy_missing_and_nonfinite_inputs():
    ore=s('OreAssay')
    with pytest.raises(u.MissingAssayError): replace(ore,bulk_density_wmt_per_m3=None).volume_to_wmt(u.Q_(1,'m^3'))
    dry=replace(ore,moisture_pct=0.,bulk_density_wmt_per_m3=None,impurities_pct=None)
    blend=dry.blend_with(dry,self_wet_mass_fraction=.5)
    assert blend.impurities_pct is None and blend.bulk_density_wmt_per_m3 is None
    alloy=s('MetalAlloyAssay')
    with pytest.raises(ValueError): alloy.gross_melt_value_per_mt.__wrapped__(alloy,{},treatment_deduction_usd_per_mt=float('nan'))
    with pytest.raises(ValueError): alloy.gross_melt_value_per_mt.__wrapped__(alloy,{alloy.base_metal:float('inf')})
    ferro=s('FerroalloyAssay')
    with pytest.raises(ValueError): replace(ferro,primary_element='C',carbon_pct=1.)
    assert replace(ferro,bulk_density_kg_per_m3=2000.).stowage_factor_m3_per_mt==.5


def test_bulk_ore_moisture_conversion_requires_measured_source():
    from commodex.core.units.assays.metals.ores import BulkOreAssay
    missing=BulkOreAssay()
    with pytest.raises(u.MissingAssayError): missing.dmt_to_wmt(1)
    with pytest.raises(u.MissingAssayError): missing.mass_at_moisture(1,target_moisture_fraction=.1)
    assert BulkOreAssay(moisture_fraction=D('.2')).mass_at_moisture(D(10),target_moisture_fraction=D(0))==8




