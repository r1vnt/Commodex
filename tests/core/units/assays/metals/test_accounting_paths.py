"""Independent grade, fineness, moisture and price-accounting equations."""
from dataclasses import replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u


def ore():
    return u.OreAssay('concentrate', 'Cu', 25., moisture_pct=10., payable_factor=.95,
                     min_deduction_pct=2., bulk_density_wmt_per_m3=2., impurities_pct={'Zn': 5.})


def battery():
    return u.BatteryMaterialAssay('lithium material', 'Li', 5., moisture_pct=10., purity_pct=95.,
                                  lce_factor_per_dmt=.2, default_recovery_rate=.8)


def bullion():
    return u.BullionAssay('dore', 'Au', .8, payable_factor=.9, standard_bar_mass_ozt=400., byproduct_fineness={'Ag': .1})


@pytest.mark.parametrize('number', [2.5, D('2.5')])
@pytest.mark.parametrize('factory,forward,inverse,unit,factor', [
    (ore, 'dmt_to_contained_metal', 'contained_metal_to_dmt', 'mt', .25),
    (ore, 'wmt_to_contained_metal', 'contained_metal_to_wmt', 'mt', .225),
    (ore, 'dmt_to_payable_metal', 'payable_metal_to_dmt', 'mt', .23),
    (ore, 'wmt_to_payable_metal', 'payable_metal_to_wmt', 'mt', .207),
    (ore, 'wmt_to_volume', 'volume_to_wmt', 'mt', .5),
    (battery, 'dmt_to_contained_metal', 'contained_metal_to_dmt', 'mt', .05),
    (battery, 'wmt_to_contained_metal', 'contained_metal_to_wmt', 'mt', .045),
    (battery, 'dmt_to_lce', 'lce_to_dmt', 'mt', .16),
    (battery, 'wmt_to_lce', 'lce_to_wmt', 'mt', .144),
    (bullion, 'gross_to_fine', 'fine_to_gross', 'ozt', .8),
    (bullion, 'gross_to_payable_fine', 'payable_fine_to_gross', 'ozt', .72),
])
def test_mass_and_stowage_factors_and_inverse(factory, forward, inverse, unit, factor, number):
    model = factory()
    original = u.Q_(number, unit)
    result = getattr(model, forward)(original)
    assert float(result.magnitude) == pytest.approx(float(number) * factor)
    assert isinstance(result.magnitude, type(number))
    restored = getattr(model, inverse)(result)
    expected_unit = {'contained_metal_to_dmt': 'dmt', 'payable_metal_to_dmt': 'dmt',
                     'contained_metal_to_wmt': 'wmt', 'payable_metal_to_wmt': 'wmt', 'lce_to_wmt': 'wmt'}.get(inverse, unit)
    if expected_unit in ('wmt', 'dmt'):
        assert restored.units == u.parse_unit(expected_unit)
    else:
        assert restored.is_compatible_with(expected_unit)
    assert float(restored.to(expected_unit).magnitude) == pytest.approx(float(number))
    with pytest.raises(TypeError):
        getattr(model, forward)('2 kilograms')


@pytest.mark.parametrize('factory,forward,inverse,factor', [
    (ore, 'dmtu_price_to_dmt_price', 'dmt_price_to_dmtu_price', 25.),
    (ore, 'dmt_price_to_wmt_price', 'wmt_price_to_dmt_price', .9),
    (battery, 'dmt_price_to_metal_price', 'metal_price_to_dmt_price', 20.),
    (battery, 'dmt_price_to_lce_price', 'lce_price_to_dmt_price', 6.25),
    (bullion, 'ozt_price_to_gram_price', 'gram_price_to_ozt_price', 1/31.1034768),
    (bullion, 'ozt_price_to_kg_price', 'kg_price_to_ozt_price', 1000/31.1034768),
    (bullion, 'fine_ozt_price_to_gross_ozt_price', 'gross_ozt_price_to_fine_ozt_price', .72),
    (bullion, 'ozt_price_to_tola_price', 'tola_price_to_ozt_price', .375),
])
@pytest.mark.parametrize('price', [-10., 0., 200.])
def test_price_denominator_equivalence_and_sign(factory, forward, inverse, factor, price):
    model = factory()
    output = getattr(model, forward)(price)
    assert output == pytest.approx(price * factor)
    assert getattr(model, inverse)(output) == pytest.approx(price)
    for name in (forward, inverse):
        with pytest.raises(ValueError):
            getattr(model, name)(float('inf'))


def test_ore_blending_conserves_dry_metal_and_additive_stowage():
    first, second = ore(), replace(ore(), grade_pct=40., moisture_pct=20., bulk_density_wmt_per_m3=4., impurities_pct={'S': 2.})
    blended = first.blend_with(second, self_wet_mass_fraction=.25)
    dry_a, dry_b = .25*.9, .75*.8
    assert blended.moisture_pct == pytest.approx(17.5)
    assert blended.grade_pct == pytest.approx((dry_a*25+dry_b*40)/(dry_a+dry_b))
    assert blended.bulk_density_wmt_per_m3 == pytest.approx(1/(.25/2+.75/4))
    assert blended.impurities_pct['Zn'] == pytest.approx(dry_a*5/(dry_a+dry_b))
    assert blended.impurities_pct['S'] == pytest.approx(dry_b*2/(dry_a+dry_b))
    assert first.stowage_factor_m3_per_wmt == .5
    assert replace(first, bulk_density_wmt_per_m3=None).stowage_factor_m3_per_wmt is None
    assert hash(first) == hash(ore())
    assert hash(replace(first, impurities_pct=None)) == hash(replace(ore(), impurities_pct=None))
    assert first.dmt_to_impurity_mass(u.Q_(100, 'mt'), 'Zn').magnitude == 5
    for model in (first, replace(first, impurities_pct=None)):
        with pytest.raises(KeyError): model.dmt_to_impurity_mass(u.Q_(1, 'mt'), 'missing')
    assert first.mass_at_moisture(u.Q_(D(100), 'mt'), 0).magnitude == 90
    assert first.mass_at_moisture(u.Q_(D(100), 'mt'), 0, source_moisture_pct=20).magnitude == 80
    with pytest.raises(ValueError):
        replace(first, min_deduction_pct=30.).payable_metal_to_dmt(u.Q_(1, 'mt'))


def test_lithium_properties_recovery_costs_and_wet_blend():
    model = battery()
    assert model.dry_mass_fraction == .9
    assert model.dmt_per_mt_contained_metal == 20
    assert model.dmt_per_mt_lce_stoichiometric == 5
    assert model.dmt_per_mt_lce_recoverable == pytest.approx(6.25)
    assert model.li2o_pct > 0
    assert model.mass_at_moisture(u.Q_(D(100), 'mt'), 0).magnitude == 90
    assert model.mass_at_moisture(u.Q_(D(100), 'mt'), 0, source_moisture_pct=20).magnitude == 80
    assert model.dmt_price_to_lce_price(100, recovery_rate=.5, conversion_cost_per_mt_lce=20) == 1020
    assert model.lce_price_to_dmt_price(1020, recovery_rate=.5, conversion_cost_per_mt_lce=20) == 100
    for name in ('dmt_to_lce', 'lce_to_dmt'):
        assert getattr(model, name)(u.Q_(D(1), 'mt'), recovery_rate=.5).magnitude > 0
        with pytest.raises(ValueError): getattr(model, name)(u.Q_(1, 'mt'), recovery_rate=0)
    for name in ('dmt_price_to_lce_price', 'lce_price_to_dmt_price'):
        with pytest.raises(ValueError): getattr(model, name)(100, recovery_rate=2)
    non_lithium = replace(model, active_metal='Ni', lce_factor_per_dmt=None)
    assert non_lithium.li2o_pct is None
    assert non_lithium.dmt_per_mt_lce_stoichiometric is None
    assert non_lithium.dmt_per_mt_lce_recoverable is None
    for name in ('dmt_to_lce', 'lce_to_dmt', 'dmt_price_to_lce_price', 'lce_price_to_dmt_price'):
        with pytest.raises(u.IncompatibleCommodityError):
            getattr(non_lithium, name)(u.Q_(1, 'mt') if name in ('dmt_to_lce', 'lce_to_dmt') else 100)
    blend = model.blend_with(replace(model, active_metal_pct=10., moisture_pct=20.), self_wet_mass_fraction=.5)
    assert blend.active_metal_pct == pytest.approx((.45*5+.4*10)/.85)
    assert blend.purity_pct == pytest.approx(95)
    assert blend.lce_factor_per_dmt == pytest.approx(.2)
    without = model.blend_with(replace(model, purity_pct=None, lce_factor_per_dmt=None), self_wet_mass_fraction=.5)
    assert without.purity_pct is None and without.lce_factor_per_dmt is None
    assert u.BatteryMaterialAssay.from_spodumene_grade(6).li2o_pct == pytest.approx(6)
    with pytest.raises(ValueError): u.BatteryMaterialAssay.from_spodumene_grade(0)


def test_bullion_byproducts_bars_karat_and_payable_blend():
    model = bullion()
    assert model.millesimal_fineness == 800 and model.karat == pytest.approx(19.2)
    assert model.effective_payable_fineness == pytest.approx(.72)
    assert replace(model, primary_metal='Ag').karat is None
    assert u.BullionAssay.from_karat(18).fineness == .75
    with pytest.raises(ValueError): u.BullionAssay.from_karat(25)
    assert model.gross_to_byproduct_fine(u.Q_(100, 'ozt'), 'Ag').magnitude == 10
    assert model.gross_to_bar_count(u.Q_(800, 'ozt')) == 2
    assert model.bar_count_to_gross(2).magnitude == 800
    with pytest.raises(ValueError): model.bar_count_to_gross(-1)
    for name, arg in [('gross_to_bar_count', u.Q_(1, 'kg')), ('bar_count_to_gross', 1)]:
        with pytest.raises(ValueError): getattr(replace(model, standard_bar_mass_ozt=None), name)(arg)
    for candidate in (model, replace(model, byproduct_fineness=None)):
        with pytest.raises(KeyError): candidate.gross_to_byproduct_fine(u.Q_(1, 'kg'), 'missing')
        assert hash(candidate) == hash(replace(candidate))
    other = replace(model, fineness=.6, payable_factor=.8, byproduct_fineness={'Cu': .2})
    blend = model.blend_with(other, self_gross_mass_fraction=.25)
    assert blend.fineness == pytest.approx(.65)
    assert blend.effective_payable_fineness == pytest.approx(.25*.8*.9+.75*.6*.8)
    assert blend.byproduct_fineness == {'Ag': .025, 'Cu': pytest.approx(.15)}
    assert replace(model, byproduct_fineness=None).blend_with(replace(other, byproduct_fineness=None), self_gross_mass_fraction=.5).byproduct_fineness is None


@pytest.mark.parametrize('factory,changes', [
    (ore, {'primary_element': ''}), (ore, {'grade_pct': 0}), (ore, {'moisture_pct': 50}),
    (ore, {'payable_factor': 0}), (ore, {'min_deduction_pct': 100}), (ore, {'bulk_density_wmt_per_m3': 0}),
    (ore, {'impurities_pct': {'S': -1}}), (ore, {'impurities_pct': {'S': 90}}),
    (battery, {'active_metal': ''}), (battery, {'active_metal_pct': 0}), (battery, {'moisture_pct': 60}),
    (battery, {'purity_pct': 0}), (battery, {'lce_factor_per_dmt': 0}), (battery, {'default_recovery_rate': 0}),
    (bullion, {'primary_metal': ''}), (bullion, {'fineness': 0}), (bullion, {'payable_factor': 0}),
    (bullion, {'standard_bar_mass_ozt': 0}), (bullion, {'byproduct_fineness': {'Ag': -1}}),
    (bullion, {'byproduct_fineness': {'Ag': .3}}),
])
def test_invalid_assay_fields_cannot_enter_accounting(factory, changes):
    with pytest.raises(ValueError): replace(factory(), **changes)


@pytest.mark.parametrize('factory,keyword,identity_field', [
    (ore, 'self_wet_mass_fraction', 'primary_element'),
    (battery, 'self_wet_mass_fraction', 'active_metal'),
    (bullion, 'self_gross_mass_fraction', 'primary_metal'),
])
def test_blends_reject_incompatible_materials_and_invalid_weights(factory, keyword, identity_field):
    model = factory()
    with pytest.raises(TypeError): model.blend_with(object(), **{keyword: .5})
    with pytest.raises(ValueError): model.blend_with(replace(model, **{identity_field: 'different'}), **{keyword: .5})
    with pytest.raises(ValueError): model.blend_with(model, **{keyword: 1.1})
