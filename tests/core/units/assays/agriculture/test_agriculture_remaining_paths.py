"""Declared agricultural metadata, process balances, and local validation paths."""
import inspect
from dataclasses import replace
from decimal import Decimal as D

import pytest

from commodex.core.units import Q_
from commodex.core.units.assays.agriculture import (
    dairy,
    feedstocks,
    fibres,
    fruit,
    grains,
    oilseeds,
    rice,
    rubber,
    seafood,
    specialty,
)
from commodex.core.units.assays.agriculture import forestry as f
from commodex.core.units.assays.agriculture import livestock as l
from commodex.core.units.assays.agriculture import softs as s
from commodex.core.units.assays.agriculture import vegetable_oils as v
from commodex.core.units.composition import ElementComposition
from tests.core.units._family_contracts import specimens


def local(assay, name, *args, **kwargs):
    """Exercise a class's physical check independently of its public guard."""
    method = getattr(type(assay), name)
    while hasattr(method, '__wrapped__'):
        method = method.__wrapped__
    return method(assay, *args, **kwargs)


def test_coffee_cocoa_sugar_process_and_optional_quality_blends():
    coffee = s.CoffeeQualitySpec(D(16), D(10), water_activity=D('.5'))
    assert coffee.roasted_to_green_mass(Q_(D(82), 'kg')).magnitude == 100
    cocoa = s.CocoaQualitySpec(D(100), D(80), D(50), free_fatty_acid_pct=D(1))
    assert cocoa.mean_bean_mass_grams == 1
    sugar = s.SugarQualitySpec(D(96), D(100), brix_pct=D(98), refining_yield_pct=D(94))
    assert replace(sugar, brix_pct=None).apparent_purity_pct is None
    assert sugar.raw_to_refined_mass(Q_(D(100), 'kg')).magnitude == 94
    for quality, optional in [(coffee, 'water_activity'), (cocoa, 'free_fatty_acid_pct'), (sugar, 'brix_pct')]:
        assert quality.blend_with(quality, self_mass_fraction=D('.25')) == quality
        missing = replace(quality, **{optional: None})
        assert getattr(quality.blend_with(missing, self_mass_fraction=D('.25')), optional) is None
        with pytest.raises(TypeError):
            quality.blend_with(None, self_mass_fraction=D('.25'))
    assert sugar.blend_with(replace(sugar, refining_yield_pct=None), self_mass_fraction=D('.5')).refining_yield_pct is None
    with pytest.raises(ValueError):
        replace(sugar, brix_pct=D(95))


@pytest.mark.parametrize('numeric', [D(100), 100.0])
def test_livestock_mass_quotes_and_missing_declarations(numeric):
    assay = l.LivestockDairyAssay('milk', 'milk', fat_pct=4, protein_pct=3)
    assert assay.milk_to_solids_kg(Q_(numeric, 'kg')).magnitude == numeric * (D('.07') if isinstance(numeric, D) else .07)
    for metric in (False, True):
        quote = assay.usd_per_cwt_to_usd_per_mt(numeric, metric_cwt=metric)
        assert float(assay.usd_per_mt_to_usd_per_cwt(quote, metric_cwt=metric)) == pytest.approx(float(numeric))
    empty = l.LivestockDairyAssay('undeclared', 'cattle')
    for method in ('live_to_carcass_mass', 'carcass_to_live_mass', 'milk_to_solids_kg'):
        with pytest.raises(ValueError):
            getattr(empty, method)(Q_(numeric, 'kg'))
    with pytest.raises(ValueError):
        l.LivestockDairyAssay('invalid', 'sheep')


def test_softs_packaging_density_and_reciprocal_quotes():
    assay = s.SoftsAssay('sample', 'coffee', bag_or_bale_kg=60)
    for method, argument in [('bulk_volume_to_mass', Q_(1, 'm^3')), ('mass_to_bulk_volume', Q_(1, 'kg'))]:
        with pytest.raises(ValueError):
            getattr(assay, method)(argument)
    empty = replace(assay, bag_or_bale_kg=None)
    with pytest.raises(ValueError):
        empty.packages_to_mass(1)
    for invalid in (-1, float('nan')):
        with pytest.raises(ValueError):
            local(assay, 'mass_to_packages', Q_(invalid, 'kg'))
        with pytest.raises(ValueError):
            local(assay, 'packages_to_mass', invalid)
    with pytest.raises(TypeError):
        local(assay, 'mass_to_packages', 1)
    with pytest.raises(ValueError):
        s.SoftsAssay('sample', 'rice')
    for number in (D(100), 100.):
        quote = assay.usd_per_mt_to_cents_per_lb(number)
        assert float(assay.cents_per_lb_to_usd_per_mt(quote)) == pytest.approx(float(number))


def test_timber_quality_geometry_and_wet_basis():
    timber = f.TimberQualitySpec.from_north_american_nominal(2, 4)
    rough = f.TimberQualitySpec.from_north_american_nominal(2, 4, surfaced='ROUGH', oven_dry_density_kg_per_m3=None)
    assert rough.actual_thickness_mm == D('50.8')
    assert rough.density_at_moisture_kg_per_m3 is None
    with pytest.raises(ValueError):
        f.TimberQualitySpec.from_north_american_nominal(3.1, 4)
    wet = replace(timber, moisture_basis='wet', moisture_content_pct=D(20))
    assert wet.oven_dry_moisture_pct == 25
    assert wet.wet_basis_moisture_pct == 20
    with pytest.raises(ValueError):
        replace(timber, moisture_basis='invalid')
    with pytest.raises(ValueError):
        replace(timber, actual_width_mm=D(200))
    volume = timber.piece_actual_volume(Q_(D(2), 'm'))
    assert volume.magnitude == timber.actual_thickness_mm * timber.actual_width_mm * 2 / D(1000000)
    for method in ('piece_actual_volume', 'piece_nominal_board_feet', 'actual_volume_to_nominal_mbf'):
        with pytest.raises(TypeError):
            local(timber, method, 1)


def test_timber_and_paper_absent_process_metadata():
    timber = f.TimberAssay(name='timber', commodity='softwood', moisture_fraction=D('.2'))
    assert timber.wet_to_dry_mass(Q_(D(100), 'kg')).magnitude == 80
    assert timber.dry_to_wet_mass(Q_(D(80), 'kg')).magnitude == 100
    for method in ('sawn_volume', 'roundwood_required'):
        with pytest.raises(ValueError):
            getattr(timber, method)(Q_(1, 'm^3'))
    with pytest.raises(ValueError):
        timber.stacked_volume(Q_(1, 'm^3'), solid_volume_fraction=0)
    paper = f.PaperAssay(name='paper', commodity='occ')
    assert not paper.as_context().funcs
    for method, quantity in [('area_to_mass', Q_(1, 'm^2')), ('mass_to_area', Q_(1, 'kg'))]:
        with pytest.raises(ValueError):
            getattr(paper, method)(quantity)


def test_pulp_local_mass_moisture_scaling_and_missing_metadata():
    pulp = f.PulpLumberAssay.nbsk_softwood_pulp()
    assert pulp.mass_at_moisture(Q_(D(100), 'mt'), target_moisture_pct=0).magnitude == 90
    for number in (D(100), 100.):
        assert float(pulp._dry_scale(number)) == .9
        assert float(pulp._dry_scale(number, air_dry=True)) == 1
    for invalid in (-1, float('nan')):
        with pytest.raises(ValueError):
            pulp._validate_mass(Q_(invalid, 'mt'))
    empty = replace(pulp, bulk_density_kg_per_m3=None, unit_package_kg=None)
    with pytest.raises(ValueError):
        empty.mass_to_bulk_volume(Q_(1, 'mt'))
    with pytest.raises(ValueError):
        empty.packages_to_mass(1)


def test_vegetable_oil_quality_conserves_ffa_across_bases():
    oil = v.VegetableOilQualitySpec(D(2), D(5), D(100), D(1))
    assert oil.neutral_oil_yield_pct() == D('96.2')
    assert oil.neutral_oil_yield_pct(refining_loss_factor=100) == 0
    assert oil.net_pure_oil_mass(Q_(D(100), 'kg')).magnitude == 99
    assert oil.net_pure_oil_mass(Q_(D(100), 'kg'), deduct_refining_ffa_loss=True).magnitude == D('96.2')
    other = replace(oil, ffa_basis='palmitic')
    blended = oil.blend_with(other, self_mass_fraction=D('.25'))
    assert blended.free_fatty_acid_pct == D('.25') * oil.free_fatty_acid_pct + D('.75') * other.ffa_on_basis('oleic')
    with pytest.raises(TypeError):
        oil.blend_with(None, self_mass_fraction=D('.5'))
    for kwargs in ({'ffa_basis': 'unknown'}, {'free_fatty_acid_pct': D(90), 'moisture_and_impurities_pct': D(10)}):
        with pytest.raises(ValueError):
            replace(oil, **kwargs)
    with pytest.raises(ValueError):
        oil.ffa_on_basis('unknown')


def test_vegetable_expansion_requires_consistent_physical_bounds():
    oil = v.VegetableOilAssay(name='oil', commodity='palm')
    with pytest.raises(ValueError):
        oil.volume_correction_factor(20)
    with pytest.raises(ValueError):
        replace(oil, thermal_expansion_per_kelvin=D('.001'))
    bounds = (Q_(D(0), 'degC'), Q_(D(40), 'degC'))
    for kwargs in ({'temperature_range': tuple(reversed(bounds))}, {'temperature_range': bounds, 'reference_temperature': Q_(50, 'degC')}):
        with pytest.raises(ValueError):
            replace(oil, **kwargs)
    extreme = replace(oil, reference_temperature=Q_(D(20), 'degC'), temperature_range=bounds, thermal_expansion_per_kelvin=D('.1'))
    with pytest.raises(ValueError):
        extreme.volume_correction_factor(0)


def physical_specimens():
    return [a for a in specimens() if type(a).__module__.startswith('commodex.core.units.assays.agriculture')]


def quantity_methods():
    cases = []
    for assay in physical_specimens():
        for name, descriptor in vars(type(assay)).items():
            if name.startswith('_') or not inspect.isfunction(descriptor):
                continue
            params = list(inspect.signature(getattr(assay, name)).parameters.values())
            if not params or 'Quantity' not in str(params[0].annotation):
                continue
            if any(p.default is inspect.Parameter.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params[1:]):
                continue
            cases.append(pytest.param(assay, name, id=type(assay).__name__ + '.' + name))
    return cases


@pytest.mark.parametrize('assay,method', quantity_methods())
def test_each_class_local_quantity_operation_requires_a_quantity(assay, method):
    with pytest.raises((TypeError, ValueError)):
        local(assay, method, None)


@pytest.mark.parametrize('assay', [a for a in physical_specimens() if hasattr(a, '_validate_mass')], ids=lambda a: type(a).__name__)
@pytest.mark.parametrize('invalid', [-1, float('nan')])
def test_each_local_agricultural_mass_validator_rejects_negative_and_nonfinite(assay, invalid):
    validator = assay._validate_mass
    if isinstance(assay, seafood.SeafoodAssay):
        with pytest.raises(ValueError):
            validator(Q_(invalid, 'kg'), Q_(1, 'kg').units)
    else:
        with pytest.raises(ValueError):
            validator(Q_(invalid, 'kg'))


@pytest.mark.parametrize('assay', [a for a in physical_specimens() if hasattr(a, 'bulk_volume_to_mass') and hasattr(a, 'bulk_density_kg_per_m3')], ids=lambda a: type(a).__name__)
def test_local_bulk_conversions_reject_negative_volume_and_require_density(assay):
    assay = replace(assay, bulk_density_kg_per_m3=500)
    with pytest.raises(ValueError):
        local(assay, 'bulk_volume_to_mass', Q_(-1, 'm^3'))
    with pytest.raises(ValueError):
        local(replace(assay, bulk_density_kg_per_m3=None), 'mass_to_bulk_volume', Q_(1, 'kg'))
    with pytest.raises(ValueError):
        local(assay, 'mass_to_bulk_volume', Q_(-1, 'kg'))


def test_seed_and_marine_local_volume_count_and_price_domains():
    crush = feedstocks.OilseedCrushAssay.soybeans_cb_60lb()
    cotton = fibres.CottonSeedLintAssay.us_upland_480lb()
    marine = seafood.FishmealMarineOilAssay.peruvian_anchoveta_super_prime()
    for number in (-1, float('nan')):
        for assay, method, arg in [(crush, 'seed_mass_to_bushels', Q_(number, 'kg')), (crush, 'bushels_to_seed_mass', number), (cotton, 'cottonseed_volume_to_mass', Q_(number, 'm^3')), (marine, 'meal_volume_to_mass', Q_(number, 'm^3'))]:
            with pytest.raises(ValueError):
                local(assay, method, arg)
    with pytest.raises(ValueError):
        cotton._validated_price(float('nan'))
    with pytest.raises(ValueError):
        local(marine, 'gross_product_value_per_mt_whole', float('nan'), 100)
    with pytest.raises(ValueError):
        s.HoneyApicultureAssay._price_parity(float('nan'), per_pound_to_tonne=True)


def test_grain_local_moisture_and_drying_charge_validation():
    grain = grains.GrainAssay.corn_56lb()
    assert grain.mass_at_moisture(Q_(D(100), 'mt'), target_moisture_pct=D(0), source_moisture_pct=D(10)).magnitude == 90
    with pytest.raises(ValueError):
        grain._effective_actual_moisture(100)
    with pytest.raises(ValueError):
        local(grain, 'drying_charge_usd', Q_(1, 'mt'), charge_per_mt_per_pct=-1)


def test_declared_components_and_unavailable_bushel_metadata():
    composition = ElementComposition({'protein': D('.2'), 'fat': D('.1'), 'starch': D('.3')})
    milk = dairy.DairyProductAssay(name='milk powder', commodity='smp', moisture_fraction=D('.1'), composition=composition)
    root = fruit.RootCropAssay(name='root', commodity='potato', moisture_fraction=D('.1'), composition=composition)
    assert milk.protein_mass(Q_(D(100), 'kg')).magnitude == 18
    assert root.starch_mass(Q_(D(100), 'kg')).magnitude == 27
    with pytest.raises(ValueError):
        milk.fat_equivalent_mass(Q_(1, 'kg'), target_fat_fraction=0, fat_recovery_fraction=1)
    crop = specialty.SpecialtyGrainAssay(name='crop', commodity='sorghum')
    for method, arg in [('mass_to_bushels', Q_(1, 'kg')), ('bushels_to_mass', 1)]:
        with pytest.raises(ValueError):
            getattr(crop, method)(arg)
    with pytest.raises(ValueError):
        oilseeds.OilseedAssay(name='seed', commodity='sesame', oil_recovery_fraction=D('.9'), dry_meal_yield_fraction=D('.5'))
    oilseeds.OilseedAssay(name='seed', commodity='sesame')


def test_feed_blend_requires_comparable_assays_and_positive_total_mass():
    feed = feedstocks.AnimalFeedAssay(name='feed', commodity='bran', moisture_fraction=D('.1'), composition=ElementComposition({'protein': D('.2')}))
    for other in (None, replace(feed, composition=None)):
        with pytest.raises(TypeError):
            feed.blend(other, Q_(1, 'kg'), Q_(1, 'kg'), name='blend')
    with pytest.raises(ValueError):
        feed.blend(replace(feed, composition=ElementComposition({'fat': D('.1')})), Q_(1, 'kg'), Q_(1, 'kg'), name='blend')
    with pytest.raises(ValueError):
        feed.blend(feed, Q_(0, 'kg'), Q_(0, 'kg'), name='blend')


def test_impossible_quality_combinations_and_zero_head_rice():
    for kwargs in ({'soluble_solids_fraction': D(0)}, {'soluble_solids_fraction': D('.8'), 'moisture_fraction': D('.3')}, {'soluble_solids_fraction': D('.5'), 'brix_reading': Q_(101, 'degree_Brix')}):
        with pytest.raises(ValueError):
            fruit.FruitConcentrateAssay(name='juice', commodity='orange', **kwargs)
    for kwargs in ({}, {'head_rice_yield_pct': D(80)}, {'head_rice_yield_pct': D(50), 'broken_rice_pct': D(50)}):
        with pytest.raises(ValueError):
            rice.RiceQualitySpec(milling_recovery_pct=D(70), **kwargs)
    zero = rice.RiceQualitySpec(milling_recovery_pct=D(70), head_rice_yield_pct=D(0))
    with pytest.raises(ValueError):
        zero.required_paddy_for_head_rice(Q_(1, 'kg'))
    with pytest.raises(ValueError):
        oilseeds.SoybeanQualitySpec(moisture_pct=D(10), protein_pct=D(60), oil_content_pct=D(40), basis_moisture_pct=D(10))
    with pytest.raises(ValueError):
        grains.CornQualitySpec(moisture_pct=D(80), broken_kernels_pct=D(20), foreign_material_pct=D(1))
    cotton = fibres.CottonQualitySpec(staple_length_mm=D(28), micronaire=D(4), strength_gpt=D(30))
    assert cotton.staple_32nds_inch == D(28) * 32 / D('25.4')
    with pytest.raises(ValueError):
        replace(cotton, leaf_grade=True)
    wool = fibres.WoolAssay.australian_merino_19micron()
    assert replace(wool, micron=None).micron is None
    rubber.RubberQualitySpec(D('.1'), D('.5'), D('.5'), D(75)).evaluate_iso2000_grade()


def test_wheat_test_weight_deltas_and_dry_gluten_material_balance():
    wheat = grains.WheatQualitySpec(D(10), D(12), test_weight=Q_(D(800), 'kg/m^3'), dry_gluten_pct=D(8))
    other = replace(wheat, test_weight=Q_(D(790), 'kg/m^3'))
    assert float(wheat.compare_to_benchmark(other)['test_weight_kg_per_hl']) == pytest.approx(1)
    assert wheat.to_material_spec().composition.components['dry_gluten'] > 0


def test_residue_fuel_energy_and_float_ginning_roundoff():
    from commodex.core.units.heat_content import HeatContentAssay
    residue = feedstocks.AgriculturalResidueAssay(name='fuel', commodity='straw', heat_content=HeatContentAssay(ncv=Q_(D(8), 'MJ/kg')))
    assert residue.fuel_energy(Q_(D(1000), 'kg'), target_unit='MJ').magnitude == 8000
    cotton = replace(fibres.CottonSeedLintAssay.us_upland_480lb(), lint_turnout_pct=33.3, cottonseed_turnout_pct=66.7)
    outputs = cotton.gin_seed_cotton(Q_(3., 'mt'))
    assert outputs['trash'].magnitude == 0
    assert sum(x.magnitude for x in outputs.values()) == pytest.approx(3)


def test_named_legacy_presets_and_sugar_price_yield():
    assert feedstocks.OilseedCrushAssay.canola_50lb().bushel_weight_lb == 50
    assert feedstocks.OilseedCrushAssay.crude_palm_oil_cpo().oil_density_kg_per_m3 > 0
    assert l.LivestockDairyAssay.live_hogs_standard().category == 'hogs'
    assert s.SoftsAssay.indian_cotton_170kg_bale().bag_or_bale_kg == 170
    sugar = s.SoftsAssay.raw_sugar_no11()
    assert float(sugar.raw_mt_price_to_refined_mt_price(D(100))) == pytest.approx(100 / .925)
    with pytest.raises(ValueError):
        local(feedstocks.OilseedCrushAssay.soybeans_cb_60lb(), 'volume_correction_factor', 101)
