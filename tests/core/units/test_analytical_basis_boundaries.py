"""Analytical metadata boundaries and independently conserved dry matter."""
import commodex.core.units.assays.agriculture.grains as _domain_assays_agriculture_grains
import commodex.core.units.heat_content as _domain_heat_content
import commodex.core.units.assays.agriculture.fibres as _domain_assays_agriculture_fibres
import commodex.core.units.assays.agriculture.forestry as _domain_assays_agriculture_forestry
import commodex.core.units.analytical_basis as _domain_analytical_basis
from dataclasses import dataclass
from decimal import Decimal as D
import pytest
import pint
import commodex.core.units as u
from commodex.core.units import analytical_basis as a


@pytest.mark.parametrize('value,error', [(True, TypeError), ('12', TypeError), (float('nan'), ValueError), (D('NaN'), ValueError), (D('sNaN'), ValueError)])
def test_quality_and_moisture_reject_invalid_numerical_metadata(value, error):
    with pytest.raises(error): _domain_assays_agriculture_grains.WheatQualitySpec(moisture_pct=value, protein_pct=12)
    with pytest.raises(error): a.moisture_pct_to_fraction(value)


@pytest.mark.parametrize('value,allow_low,allow_high', [(0, False, True), (100, True, False), (-1, True, True), (101, True, True)])
def test_shared_percentage_validator_obeys_open_and_closed_bounds(value, allow_low, allow_high):
    with pytest.raises(ValueError):
        a._agricultural_quality_pct(value, 'constituent', allow_low=allow_low, allow_high=allow_high)


def test_positive_dimensions_and_nonempty_species_are_required():
    for thickness in (0, -1):
        with pytest.raises(ValueError): _domain_assays_agriculture_forestry.TimberQualitySpec.from_north_american_nominal(thickness, 4)
    with pytest.raises(ValueError): _domain_assays_agriculture_forestry.TimberQualitySpec.from_north_american_nominal(2, 4, species=' ')
    with pytest.raises(ValueError): a._agricultural_quality_nonneg(-1, 'mass')
    with pytest.raises(TypeError): a._agricultural_quality_mass_kg(D(1))


@pytest.mark.parametrize('value,expected_type', [(1, D), (1., float), (D(1), D)])
def test_nominal_lumber_volume_preserves_numeric_policy_and_exact_dimensions(value, expected_type):
    specification = _domain_assays_agriculture_forestry.TimberQualitySpec.from_north_american_nominal(2, 4)
    result = specification.nominal_mbf_to_actual_volume(value)
    expected = D('2.359737216') * D(21) / 32
    assert isinstance(result.magnitude, expected_type)
    assert float(result.to('m^3').magnitude) == pytest.approx(float(expected), rel=1e-14)
    assert float(specification.actual_volume_to_nominal_mbf(result)) == pytest.approx(1., rel=1e-14)


@pytest.mark.parametrize('fraction', [None, D(0)])
def test_inverse_processing_yield_requires_positive_recovery(fraction):
    with pytest.raises(ValueError, match='Positive'):
        a._agricultural_families_inverse(u.Q_(D(1), 'kg'), fraction, 'recovery')


def test_quality_threshold_bounds_and_signed_excursions():
    with pytest.raises(ValueError): a.QualityThreshold(min_value=2, max_value=1)
    rule = a.QualityThreshold(min_value=1, max_value=3)
    assert [rule.deviation(x) for x in (0, 1, 2, 3, 4)] == [D(-1), D(0), D(0), D(0), D(1)]
    assert rule.passes(1) and rule.passes(3) and not rule.passes(4)


def test_quality_audits_reject_missing_or_untyped_thresholds():
    @dataclass
    class Lot(a.AgriculturalQualityBase):
        protein: D = D(12)
        unknown: object = None
    lot = Lot()
    for thresholds, error in [({'protein': 10}, TypeError), ({'absent': a.QualityThreshold()}, KeyError), ({'unknown': a.QualityThreshold()}, ValueError)]:
        with pytest.raises(error): lot.evaluate_thresholds(thresholds)
    assert lot.evaluate_thresholds({'protein': a.QualityThreshold(min_value=12)}).passed
    with pytest.raises(TypeError): lot.compare_to_benchmark(_domain_assays_agriculture_grains.WheatQualitySpec(moisture_pct=12, protein_pct=12))
    assert lot.compare_to_benchmark(Lot(protein=D(10))) == {'protein': D(2)}


def test_quality_adapter_is_idempotent_and_rejects_unknown_products():
    spec = _domain_assays_agriculture_grains.WheatQualitySpec(moisture_pct=12, protein_pct=12)
    assert a.quality_spec_from_assay(spec) is spec
    with pytest.raises(TypeError): a.quality_spec_from_assay(object())
    with pytest.raises(TypeError): a.quality_spec_from_assay(u.GrainAssay.oats_32lb())


@pytest.mark.parametrize('value', [-1, 100])
def test_moisture_percent_boundaries_are_strict(value):
    with pytest.raises(ValueError): a.moisture_pct_to_fraction(value)
    with pytest.raises(ValueError): a.moisture_pct_to_fraction(0, allow_zero=False)


@pytest.mark.parametrize('kwargs', [{}, {'moisture': .1, 'moisture_pct': 10}])
def test_dry_matter_requires_one_unambiguous_moisture_measure(kwargs):
    with pytest.raises(ValueError): _domain_analytical_basis.dry_matter_fraction(**kwargs)


@pytest.mark.parametrize('loss', [-.1, 1, D('NaN')])
def test_handling_loss_rejects_out_of_domain_values(loss):
    with pytest.raises(ValueError): a.moisture_level_ratio(.2, .1, handling_loss_fraction=loss)
    with pytest.raises(ValueError): _domain_analytical_basis.convert_moisture_mass(D(10), source_moisture=.2, target_moisture=.1, handling_loss_fraction=loss)


@pytest.mark.parametrize('unit,target', [('MJ', 'kg'), ('kg', 'm^3'), ('contained_metal_tonne', 'kg'), ('kg', 'payable_mt')])
def test_moisture_conversion_cannot_cross_physical_or_contained_mass_boundaries(unit, target):
    with pytest.raises((pint.DimensionalityError, ValueError)):
        _domain_analytical_basis.convert_moisture_mass(u.Q_(D(10), unit), source_moisture=.2, target_moisture=.1, target_unit=target)


def test_dry_to_wet_output_and_negative_mass_policies_are_explicit():
    with pytest.raises(u.IncompatibleAnalyticalBasisError):
        _domain_analytical_basis.convert_moisture_mass(u.Q_(D(10), 'kg'), source_moisture=0, target_moisture=.2, target_unit='dmt')
    for mass in (D(-10), u.Q_(D(-10), 'kg')):
        with pytest.raises(u.InvalidPhysicalStateError):
            _domain_analytical_basis.convert_moisture_mass(mass, source_moisture=.2, target_moisture=0)
    with pytest.raises(TypeError): _domain_analytical_basis.convert_moisture_mass(10, source_moisture=.2, target_moisture=0, target_unit='kg')
    with pytest.raises(ValueError): a.rebase_moisture_intensive(-1, source_moisture=.2, target_moisture=0, allow_negative=False)


def test_wet_dry_rebasing_conserves_mass_times_intensive_property():
    for source, target in ((D(0), D('.2')), (D('.2'), D(0)), (D('.2'), D('.1')), (D('.1'), D('.1'))):
        mass = _domain_analytical_basis.convert_moisture_mass(D(100), source_moisture=source, target_moisture=target)
        price = a.rebase_moisture_intensive(D(36), source_moisture=source, target_moisture=target)
        assert abs(mass * price - D(3600)) < D('1e-20')


def test_analytical_public_aliases_preserve_class_identity():
    from commodex.core.units import advanced
    assert advanced.UltimateAnalysis is _domain_heat_content.UltimateAnalysis
    with pytest.raises(AttributeError): getattr(a, 'missing_basis')


@pytest.mark.parametrize('unit,source,target', [('dmt',D('.2'),D(0)),('wmt',D(0),D('.2'))])
def test_bulk_basis_tags_cannot_contradict_the_declared_source_moisture(unit,source,target):
    with pytest.raises(pint.DimensionalityError):
        _domain_analytical_basis.convert_moisture_mass(u.Q_(D(1),unit),source_moisture=source,target_moisture=target)


def test_cotton_assay_adapter_keeps_explicit_physical_staple_units():
    quality = a.quality_spec_from_assay(u.SoftsAssay.us_cotton_480lb_bale())
    assert isinstance(quality,_domain_assays_agriculture_fibres.CottonQualitySpec)
    assert quality.staple_length_mm == D('28.575')
