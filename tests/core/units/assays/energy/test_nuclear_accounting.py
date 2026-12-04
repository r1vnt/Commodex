"""Uranium compound stoichiometry and independent isotope balance oracles."""
from dataclasses import replace
from decimal import Decimal as D
import math
import pytest
import commodex.core.units as u


@pytest.mark.parametrize('number', [2., D(2)])
@pytest.mark.parametrize('loss', [False, True])
def test_compound_and_enrichment_mass_balances(number, loss):
    assay = u.UraniumAssay('test enrichment', 4.5, .711, .25, .5)
    quantity = u.Q_(number, 'kg')
    # Atomic weights independently used for the compound formulae.
    uranium, oxygen, fluorine = 238.02891, 15.999, 18.998403163
    for forward, inverse, factor in [
        ('kgu_to_uf6_mass', 'uf6_mass_to_kgu', (uranium+6*fluorine)/uranium),
        ('kgu_to_uo2_mass', 'uo2_mass_to_kgu', (uranium+2*oxygen)/uranium),
    ]:
        output = getattr(assay, forward)(quantity)
        assert float(output.magnitude) == pytest.approx(float(number)*factor, rel=2e-5)
        assert float(getattr(assay, inverse)(output).magnitude) == pytest.approx(float(number))
    converted = assay.u3o8_to_natural_kgu(quantity, include_conversion_loss=loss)
    assert float(converted.magnitude) == pytest.approx(float(number)*3*uranium/(3*uranium+8*oxygen)*(.995 if loss else 1), rel=2e-5)
    assert float(assay.natural_kgu_to_u3o8(converted, include_conversion_loss=loss).to('kg').magnitude) == pytest.approx(float(number))
    product, feed, tails = quantity, assay.eup_to_feed_kgu(quantity), assay.eup_to_tails_kgu(quantity)
    p, f, w = (float(q.magnitude) for q in (product, feed, tails))
    assert f == pytest.approx(p+w)
    assert f*.00711 == pytest.approx(p*.045+w*.0025)
    assert float(assay.feed_kgu_to_eup(feed).magnitude) == pytest.approx(p)
    yellowcake = assay.eup_to_u3o8(quantity, include_conversion_loss=loss)
    assert float(assay.u3o8_to_eup(yellowcake, include_conversion_loss=loss).magnitude) == pytest.approx(p)
    def value(x): return (1-2*x)*math.log((1-x)/x)
    expected_swu = p*value(.045)+w*value(.0025)-f*value(.00711)
    assert assay.required_swu(quantity) == pytest.approx(expected_swu)
    assert float(assay.eup_to_thermal_energy(quantity).magnitude) == pytest.approx(p*45*24)
    assert float(assay.eup_to_electrical_energy(quantity).magnitude) == pytest.approx(p*45*24*.33)


def test_natural_and_depleted_fuel_have_no_enrichment_work():
    for assay in (u.UraniumAssay.natural_uranium(), u.UraniumAssay.depleted_tails()):
        assert not assay.is_enriched
        assert assay.feed_to_product_ratio == 1
        assert assay.tails_to_product_ratio == assay.swu_per_kg_u == 0
    assert u.UraniumAssay.haleu_19_75pct().product_u235_pct == 19.75


def test_fuel_cycle_cost_and_optimal_tails_satisfy_independent_cost_derivative():
    assay = u.UraniumAssay.leu_4_5pct()
    feed = float(assay.eup_to_feed_kgu(u.Q_(1, 'kg')).magnitude)
    yellowcake = float(assay.eup_to_u3o8(u.Q_(1, 'kg')).to('lb').magnitude)
    assert assay.eup_cost_per_kgu(80, 20, 100) == pytest.approx(yellowcake*80+feed*20+assay.swu_per_kg_u*100)
    optimum = assay.optimal_tails_u235_pct(200, 100)
    center = replace(assay, tails_u235_pct=optimum)
    def cost(model): return model.feed_to_product_ratio*200+model.swu_per_kg_u*100
    assert cost(center) < cost(replace(center, tails_u235_pct=optimum-.001))
    assert cost(center) < cost(replace(center, tails_u235_pct=optimum+.001))
    blend = assay.blend_with(replace(assay, product_u235_pct=2), self_u_mass_fraction=.4)
    assert blend.product_u235_pct == pytest.approx(.4*4.5+.6*2)


@pytest.mark.parametrize('changes', [{'product_u235_pct': 0}, {'feed_u235_pct': 0},
    {'tails_u235_pct': 0}, {'conversion_loss_pct': 10}, {'tails_u235_pct': .8}])
def test_invalid_fuel_cycle_inputs(changes):
    with pytest.raises(ValueError): replace(u.UraniumAssay.leu_4_5pct(), **changes)


def test_fuel_cycle_methods_reject_invalid_parameters():
    assay, mass = u.UraniumAssay.leu_4_5pct(), u.Q_(1, 'kg')
    with pytest.raises(TypeError): assay.kgu_to_uf6_mass(1)
    with pytest.raises(ValueError): assay.eup_to_thermal_energy(mass, burnup_gwd_per_mtu=0)
    with pytest.raises(ValueError): assay.eup_to_electrical_energy(mass, thermal_efficiency=2)
    with pytest.raises(ValueError): assay.eup_cost_per_kgu(-1, 1, 1)
    with pytest.raises(ValueError): assay.optimal_tails_u235_pct(0, 1)
    with pytest.raises(ValueError): assay.optimal_tails_u235_pct(1, 1, feed_u235_pct=100)
    with pytest.raises(TypeError): assay.blend_with(None, self_u_mass_fraction=.5)
    with pytest.raises(ValueError): assay.blend_with(assay, self_u_mass_fraction=2)
