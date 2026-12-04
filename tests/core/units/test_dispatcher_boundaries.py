"""Dispatcher option conflicts and numerical sensitivities use explicit routes."""
from commodex.core.units.config import conversion_policy as _test_conversion_policy
import commodex.core.units.conversions as _domain_conversions
from dataclasses import dataclass, replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from commodex.core.units import conversions as c


@_test_conversion_policy('legacy')
@pytest.mark.parametrize('options,error', [
    ({'gas_conservation':'total_gas'},u.MissingReferenceConditionsError),
    ({'source_reference':u.GasReferenceConditions.from_standard('iso15')},u.MissingReferenceConditionsError),
    ({'target_reference':u.GasReferenceConditions.from_standard('iso15')},u.MissingReferenceConditionsError),
    ({'source_reference':u.GasReferenceConditions.from_standard('iso15'),
      'target_reference':u.GasReferenceConditions.from_standard('iso15'),'assay':object()},u.UnsupportedConversionError),
    ({'liquid_method':object()},u.MissingReferenceConditionsError),
    ({'liquid_method':object(),'liquid_observed_state':object(),'observed_temp':20},u.UnsupportedConversionError),
    ({'observed_temp':20,'strict':True},u.StandardsApplicabilityError),
    ({'observed_temp':20},u.MissingReferenceConditionsError),
    ({'liquid_method':object(),'liquid_observed_state':object()},TypeError),
    ({'latent_heat_mj_per_kg_water':2},u.UnsupportedConversionError),
    ({'energy_process':object()},TypeError),
])
def test_dispatcher_rejects_conflicting_or_incomplete_modes(options,error):
    with pytest.raises(error): u.convert(u.Q_(1,'kg'),'g',**options)


@pytest.mark.parametrize('source,target,options,error', [
    ('kg','USD',{},ValueError),('USD','kg',{},ValueError),
    ('USD/kg','EUR/kg',{},u.MissingFXRateError),
    ('USD/kg','USD/kg',{'target_currency':'USD/kg'},ValueError),
    ('USD/kg','USD/kg',{'target_currency':'kg'},ValueError),
    ('USD/kg','USD/kg',{'source_currency':'EUR'},ValueError),
    ('Pa','bar',{'liquid_method':object(),'liquid_observed_state':object()},ValueError),
])
def test_dispatcher_endpoint_and_currency_contracts(source,target,options,error):
    with pytest.raises(error): u.convert(u.Q_(1,source),target,**options)


class BadVolumeCorrection:
    def volume_correction_factor(self,temperature): return -1


class ExtensionSpecification:
    def convert_quantity(self,quantity,target_unit,*,basis=None):
        return quantity.to(target_unit)


class InvalidSpecification:
    def convert_quantity(self,quantity,target_unit,*,basis=None): return 1


@_test_conversion_policy('legacy')
def test_dispatcher_validates_extension_results_and_preserves_internal_exceptions():
    with pytest.raises(u.InvalidPhysicalStateError):
        u.convert(u.Q_(1,'m^3'),'m^3',assay=BadVolumeCorrection(),observed_temp=20)
    with pytest.raises(TypeError): u.convert(u.Q_(1,'kg'),'g',assay=InvalidSpecification())
    with pytest.raises(u.UnsupportedConversionError):
        u.convert(u.Q_(1,'kg'),'g',assay=ExtensionSpecification(),active_only=True)
    assert u.convert(u.Q_(D(1),'kg'),'g',assay=ExtensionSpecification()).magnitude == 1000
    class BrokenSpecification:
        def convert_quantity(self,quantity,target_unit,*,basis=None):
            raise RuntimeError('calibration failed')
    with pytest.raises(RuntimeError,match='calibration failed'):
        u.convert(u.Q_(1,'kg'),'g',assay=BrokenSpecification())


def test_dispatcher_currency_override_fixing_map_and_notional_preservation():
    result = u.convert(u.Q_(D(100),'USD/kg'),'USD',target_currency='EUR',rates={'USD':D(1),'EUR':D('.9')},return_metadata=True)
    assert result.quantity == u.Q_(D(90),'EUR/kg')
    assert result.classification == 'market_dependent'
    assert result.reference_conditions.parameters['fx_rate'] == D('.9')
    settled = u.convert(u.Q_(1.235,'USD'),'USD',quantize_settlement=True)
    assert settled.magnitude == D('1.24')


@pytest.mark.parametrize('parameter', ['density','density_kg_per_m3','api_gravity','specific_gravity','bbl_per_mt'])
def test_crude_sensitivity_perturbations_rebuild_exactly_one_specification(parameter):
    assay = u.CrudeAssay.brent()
    base = _domain_conversions._extract_assay_base_parameters(u.Q_(D(1),'bbl'),assay)
    params = {**base,parameter:base[parameter]*D('1.001')}
    changed = _domain_conversions._perturb_assay_for_uncertainty(assay,params,base)
    field = 'density_kg_per_m3' if parameter == 'density' else parameter
    assert getattr(changed,field) == pytest.approx(float(params[parameter]))
    assert assay is _domain_conversions._perturb_assay_for_uncertainty(assay,base,base)
    assert assay.name == changed.name


@pytest.mark.parametrize('parameter', ['btu_per_scf','gcv_btu_per_scf','ncv_btu_per_scf','relative_density','mmbtu_per_mt_lng'])
def test_gas_sensitivity_perturbations_preserve_unmodified_fields(parameter):
    assay = u.GasAssay('test gas',gcv_btu_per_scf=1100,ncv_btu_per_scf=1000,relative_density=.7)
    base = _domain_conversions._extract_assay_base_parameters(u.Q_(1,'scf'),assay)
    params = {**base,parameter:base[parameter]*D('1.001')}
    changed = _domain_conversions._perturb_assay_for_uncertainty(assay,params,base)
    field = 'gcv_btu_per_scf' if parameter == 'btu_per_scf' else parameter
    assert getattr(changed,field) == pytest.approx(float(params[parameter]))
    assert changed.name == assay.name


@dataclass(frozen=True)
class LabSpecification:
    density: object = D(800)
    moisture_pct: float = 10.
    measured: object = None
    enabled: bool = True


def test_dataclass_sensitivities_preserve_quantity_decimal_and_float_fields():
    for density in (D(800),800.,u.Q_(D(800),'kg/m^3')):
        model = LabSpecification(density=density,measured=u.Q_(D(1),'kg'))
        base = _domain_conversions._extract_assay_base_parameters(u.Q_(D(1),'m^3'),model,fx_cross_rate=D('.9'),moisture_fraction=D('.2'),grade=D('.5'))
        assert base['fx_rate'] == D('.9') and base['grade'] == D('.5') and 'enabled' not in base
        changed = _domain_conversions._perturb_assay_for_uncertainty(model,{**base,'density':D(900),'measured':D(2),'moisture_pct':D(20)},base)
        assert changed.moisture_pct == 20
        assert changed.measured == u.Q_(D(2),'kg')
        assert (changed.density.magnitude if hasattr(changed.density,'magnitude') else changed.density) == 900
    assert _domain_conversions._perturb_assay_for_uncertainty(None,{'quantity':2},{'quantity':1}) is None
    opaque = object()
    assert _domain_conversions._perturb_assay_for_uncertainty(opaque,{'quantity':2},{'quantity':1}) is opaque


def test_fx_sensitivity_matches_an_independent_derivative():
    result = u.convert(u.Q_(D(100),'USD/kg'),'EUR/kg',rates={'USD/EUR':D('.9')},return_metadata=True,
                       uncertainties={'fx_rate':D('.01')})
    assert result.quantity.magnitude == 90 and result.uncertainty == 1


def test_fraction_sensitivity_rebases_percentage_fields_without_silent_zero_derivative():
    model = LabSpecification()
    base = _domain_conversions._extract_assay_base_parameters(u.Q_(1,'kg'),model)
    changed = _domain_conversions._perturb_assay_for_uncertainty(model,{**base,'moisture_fraction':D('.2')},base)
    assert changed.moisture_pct == 20 and model.moisture_pct == 10


def test_gas_metadata_does_not_invent_unknown_density_or_lng_heat():
    model = u.GasAssay(gcv_btu_per_scf=1000)
    base = _domain_conversions._extract_assay_base_parameters(u.Q_(1,'scf'),model)
    assert 'relative_density' not in base and 'mmbtu_per_mt_lng' not in base
    result = u.convert(u.Q_(D(1),'scf'),'MMBtu_it',assay=model,return_metadata=True)
    assert abs(result.quantity.magnitude - D('.001')) < D('1e-22')
    assert result.reference_conditions.parameters['relative_density'] is None
