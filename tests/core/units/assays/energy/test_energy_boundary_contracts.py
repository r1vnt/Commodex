"""Boundary and conservation checks for energy assays."""
from dataclasses import replace
from decimal import Decimal
import math

import pytest

from commodex.core.units.registry import ureg
from commodex.core.units.assays.energy.biomass import BiomassAssay
from commodex.core.units.assays.energy.coal import CoalAssay
from commodex.core.units.assays.energy.petcoke import PetcokeAssay
from commodex.core.units.assays.energy.bitumen import BitumenAssay
from commodex.core.units.assays.energy.petroleum import CrudeAssay
from commodex.core.units.assays.energy.refining import DistillationCut, RefineryCrudeAssay

Q = ureg.Quantity


def test_solid_fuel_properties_and_moisture_conservation():
    biomass = BiomassAssay(lhv_gj_per_mt_ar=18, ash_db_pct=2)
    coke = PetcokeAssay('coke', 7500, 8000)
    for assay in (biomass, coke):
        assert assay.lhv_mwh_per_mt_ar * 3.6 == pytest.approx(assay.lhv_gj_per_mt_ar)
        assert assay.hhv_mwh_per_mt_ar * 3.6 == pytest.approx(assay.hhv_gj_per_mt_ar)
        assert assay.lhv_mmbtu_per_mt_ar * 1.05505585262 == pytest.approx(assay.lhv_gj_per_mt_ar)
        assert assay.hhv_mmbtu_per_mt_ar * 1.05505585262 == pytest.approx(assay.hhv_gj_per_mt_ar)
        assert assay.stowage_factor_m3_per_wmt * assay.bulk_density_kg_per_m3 == pytest.approx(1000)
        mass = assay.mass_at_moisture(Q(100, 'tonne'), 15)
        explicit = assay.mass_at_moisture(Q(100, 'tonne'), 15, source_moisture_pct=8)
        assert mass == explicit
        assert mass.magnitude * .85 == pytest.approx(92)
        projected = assay.at_moisture(15, name='wet fuel')
        assert projected.name == 'wet fuel'
        assert projected.hhv_gj_per_mt_ar / .85 == pytest.approx(assay.hhv_gj_per_mt_ar / .92)
        with pytest.raises(ValueError):
            assay.at_moisture(100)
    assert biomass.ash_ar_pct == pytest.approx(1.84)
    assert BiomassAssay(lhv_gj_per_mt_ar=18).ash_ar_pct is None
    assert biomass.lhv_gj_per_m3_bulk == pytest.approx(11.7)
    assert biomass.lhv_gj_per_mt_db > biomass.lhv_gj_per_mt_ar
    assert biomass.lhv_kcal_per_kg_ar * .0041868 == pytest.approx(18)
    assert biomass.hhv_kcal_per_kg_ar * .0041868 == pytest.approx(biomass.hhv_gj_per_mt_ar)
    assert biomass.blend_with(BiomassAssay(lhv_gj_per_mt_ar=20), self_wet_mass_fraction=.5).ash_db_pct is None
    with pytest.raises(ValueError):
        BiomassAssay()
    with pytest.raises(ValueError):
        BiomassAssay(lhv_gj_per_mt_ar=18, hhv_gj_per_mt_ar=20)


def test_coal_benchmarks_and_prices():
    for kw in ({}, {'nar_kcal_per_kg': 6000, 'gar_kcal_per_kg': 6500},
               {'gad_kcal_per_kg': 6000}, {'nar_kcal_per_kg': 6000, 'ash_pct': 95},
               {'gar_kcal_per_kg': 10}):
        with pytest.raises(ValueError):
            CoalAssay(**kw)
    coal = CoalAssay(gar_btu_per_lb=12000, inherent_moisture_pct=3, ash_pct=10)
    assert coal.gar_btu_per_lb == pytest.approx(12000)
    assert coal.gad_kcal_per_kg > coal.gar_kcal_per_kg
    assert coal.dry_basis_kcal_per_kg == pytest.approx(coal.gar_kcal_per_kg / .9)
    assert coal.nar_btu_per_lb < coal.gar_btu_per_lb
    assert coal.mwh_per_mt_gar * 3.6 == pytest.approx(coal.gj_per_mt_gar)
    assert coal.mmbtu_per_mt_gar * 1.05505585262 == pytest.approx(coal.gj_per_mt_gar)
    assert coal.daf_kcal_per_kg == pytest.approx(coal.gar_kcal_per_kg / .8)
    assert CoalAssay(nar_kcal_per_kg=6000).daf_kcal_per_kg is None
    assert coal.wmt_to_dmt(Q(100, 'tonne')).magnitude == pytest.approx(90)
    assert coal.dmt_to_wmt(Q(90, 'tonne')).magnitude == pytest.approx(100)
    assert coal.pro_rata_price(100, 6000, basis='gar') == pytest.approx(coal.gar_kcal_per_kg / 60)
    with pytest.raises(ValueError):
        coal.pro_rata_price(100, basis='unknown')
    assert coal.blend_with(coal, self_mass_fraction=.5).inherent_moisture_pct == 3


def test_hot_bitumen_volume_round_trip_and_optional_properties():
    assay = BitumenAssay('bitumen', 1020)
    assert assay.specific_gravity == pytest.approx(1020 / 999.102)
    mass = Q(Decimal(100), 'tonne')
    hot = assay.mass_to_observed_volume(mass, Q(150, 'degC'))
    restored = assay.observed_volume_to_mass(hot, 150)
    assert restored.magnitude == pytest.approx(Decimal(100))
    assert assay.density_at_temp(150) < assay.density_kg_per_m3
    with pytest.raises(TypeError):
        assay.observed_volume_to_mass(100, 150)
    with pytest.raises(ValueError):
        assay.volume_correction_factor(math.nan)
    with pytest.raises(ValueError):
        assay.blend_with(replace(assay, reference_temp_c=20), self_mass_fraction=.5)
    result = assay.blend_with(assay, self_mass_fraction=.5)
    assert result.penetration_dmm is None and result.softening_point_c is None and result.sulphur_pct is None


def test_refinery_cut_validation_economics_and_blending():
    bulk = CrudeAssay(api_gravity=30)
    def cut(**kwargs):
        return DistillationCut(**dict(name='oil', tbp_start_c=0, tbp_end_c=500,
                                      yield_vol_pct=100, yield_wt_pct=100, specific_gravity=.9, **kwargs))
    base = cut()
    for kw in ({'tbp_end_c': 0}, {'yield_vol_pct': -1}, {'yield_wt_pct': 101}, {'specific_gravity': 0}):
        with pytest.raises(ValueError):
            replace(base, **kw)
    for kw in ({'bulk': None}, {'cuts': ()}, {'cuts': (replace(base, yield_vol_pct=90),)},
               {'cuts': (replace(base, yield_wt_pct=90),)}):
        with pytest.raises((ValueError, TypeError)):
            RefineryCrudeAssay(**({'bulk': bulk, 'cuts': (base,)} | kw))
    half = replace(base, yield_vol_pct=50, yield_wt_pct=50)
    with pytest.raises(ValueError, match='Overlapping'):
        RefineryCrudeAssay(bulk, (half, half))
    refinery = RefineryCrudeAssay(bulk, (base,), viscosity_cst_50c=10, nickel_ppm=5, vanadium_ppm=8, ccr_wt_pct=2)
    assert refinery.cut_yields_vol() == {'oil': 1}
    assert refinery.gross_product_worth({'oil': 100}, refinery_fuel_loss_pct=5) == 95
    assert refinery.netback_margin({'oil': 100}, 70, variable_processing_cost_per_bbl=3) == 27
    with pytest.raises(ValueError):
        refinery.gross_product_worth({'oil': 100}, refinery_fuel_loss_pct=25)
    with pytest.raises(KeyError):
        refinery.gross_product_worth({})
    result = refinery.blend_with(refinery, self_volume_fraction=.5)
    assert result.viscosity_cst_50c == pytest.approx(10)
    assert result.nickel_ppm == pytest.approx(5)
    with pytest.raises(ValueError):
        refinery.blend_with(replace(refinery, cuts=(replace(base, name='other'),)), self_volume_fraction=.5)
    zero = replace(base, name='zero', tbp_start_c=-100, tbp_end_c=0, yield_vol_pct=0, yield_wt_pct=0)
    with_zero = replace(refinery, cuts=(zero, base), viscosity_cst_50c=None)
    assert with_zero.blend_with(with_zero, self_volume_fraction=.5).cuts[0].specific_gravity == .9
