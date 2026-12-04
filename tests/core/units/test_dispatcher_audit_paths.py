"""Audit trails for combined physical, financial, and declared process routes."""
from dataclasses import dataclass
from decimal import Decimal as D

import pint
import pytest

from commodex.core.units import conversions as c
from commodex.core.units.registry import Q_, ureg, create_registry, use_registry
from commodex.core.units.types import PhysicalQuantity, PositionQuantity
from commodex.core.units.processing import GenerationProcess
from commodex.core.units.heat_content import HeatContentAssay
from commodex.core.units.exceptions import UnsupportedConversionError, IncompatibleAnalyticalBasisError, MissingAssayError
from commodex.core.units.assays.energy.petroleum import CrudeAssay, LiquidApplicability, LiquidProductSpec, LiquidState, constant_coefficient_liquid_method
from commodex.core.units.assays.energy.biofuels import CleanFuelAssay
from commodex.core.units.assays.energy.bitumen import BitumenAssay
from commodex.core.units.assays.energy.natural_gas import GasAssay
from commodex.core.units.assays.energy.coal import CoalAssay
from commodex.core.units.assays.agriculture.feedstocks import EthanolFeedstockAssay


def test_local_energy_helpers_and_context_preserve_declared_basis():
    assert c._is_energy_unit('MWh_th')
    for value in (0, 1):
        with pytest.raises(ValueError):
            c._dirac_value_function(value)
    coal = CoalAssay.api2_cif_ara()
    with ureg.context(c.create_coal_heating_context(coal, basis='gar')):
        assert Q_(D(1), 'mt').to('GJ').magnitude == D(str(coal.gj_per_mt_gar))
    ctx = c.create_clean_fuel_context(CleanFuelAssay('gas', 120, 140, density_kg_per_nm3=.09))
    assert len(ctx.funcs) == 4


def test_pressure_alias_and_ore_price_do_not_bypass_semantic_basis():
    assert c.differential_pressure(Q_(D(2), 'bara'), Q_(D(1), 'barg'), p_atm=Q_(D(1), 'bara')).magnitude == 0
    with pytest.raises(UnsupportedConversionError):
        c.convert_ore_moisture_price(Q_(1, 'USD/contained_metal_tonne'), 'dmt', 10)
    with pytest.raises(ValueError, match='currency'):
        c._numerator_currency_iso(Q_(1, 'kg'))
    with pytest.raises(pint.DimensionalityError):
        c._convert_contextual_quantity(Q_(1, 'wmt'), ureg.dmt, [])


def test_context_edge_failure_and_incompatible_time_exponents_cannot_claim_conversion():
    context = pint.Context()
    def broken(reg, quantity):
        raise pint.DimensionalityError(quantity.units, 'm^3')
    context.add_transformation('[mass]', '[length] ** 3', broken)
    for target in (ureg.meter ** 3 / ureg.second, ureg.meter ** 3 / ureg.second ** 2):
        with ureg.context(context), pytest.raises(pint.DimensionalityError):
            c._convert_contextual_quantity(Q_(1, 'kg/s'), target, [context])


@pytest.mark.parametrize('assay', [GasAssay.henry_hub(), EthanolFeedstockAssay('corn', 'corn', 56, 2.8, 17)])
def test_identity_conversion_retains_assay_specific_audit_classification(assay):
    source, target = ('scf', 'kg') if isinstance(assay, GasAssay) else ('kg', 'm^3')
    result = c.convert(Q_(D(1), source), target, assay=assay, return_metadata=True)
    assert result.quantity.magnitude > 0
    assert result.classification == ('composition_dependent' if isinstance(assay, GasAssay) else 'estimated_or_measured_yield')


@pytest.mark.parametrize('target,classification', [('dmt', 'assay_dependent'), ('contained_metal_tonne', 'assay_dependent')])
def test_bulk_dispatcher_records_explicit_moisture_and_grade_overrides(target, classification):
    result = c.convert(Q_(D(1), 'wmt'), target, moisture_fraction=D('.1'), grade=D('.5'), return_metadata=True)
    assert result.quantity.magnitude == (D('.9') if target == 'dmt' else D('.45'))
    assert result.classification == classification
    assert result.reference_conditions.parameters['moisture_fraction_override'] == D('.1')
    assert result.reference_conditions.parameters['grade_override'] == D('.5')


def test_combined_fx_and_density_audit_records_intermediate_quote():
    result = c.convert(Q_(D(80), 'USD/bbl'), 'EUR/mt', assay=CrudeAssay.brent(), rates={'USD/EUR': D('.9')}, return_metadata=True)
    assert len(result.conversion_path) == 3
    assert ureg.Unit(result.conversion_path[1]) == ureg.EUR / ureg.bbl
    assert result.quantity.magnitude > 0


@pytest.mark.parametrize('thermal', [False, True])
def test_legacy_observed_temperature_correction_is_recorded_and_estimated(thermal):
    assay = BitumenAssay('test', 1000, 40)
    heat = HeatContentAssay(gcv=Q_(D(40), 'MJ/kg'), ncv=Q_(D(38), 'MJ/kg'), density=Q_(D(1000), 'kg/m^3')) if thermal else None
    result = c.convert(Q_(D(1), 'm^3'), 'MJ' if thermal else 'kg', assay=assay, heat_content=heat,
                       observed_temp=60, policy='legacy', return_metadata=True)
    assert result.quantity.magnitude > 0
    assert 'legacy_vcf_correction' in result.conversion_path
    assert result.reference_conditions.parameters['observed_temperature'] == 60
    assert result.estimated


def test_declared_ctpl_method_and_state_survive_audit():
    state = LiquidState(Q_(D(25), 'degC'), Q_(D(101325), 'paa'))
    bounds = LiquidApplicability((Q_(0, 'degC'), Q_(80, 'degC')), (Q_(10000, 'Pa'), Q_(5000000, 'Pa')),
                                 (Q_(500, 'kg/m^3'), Q_(1200, 'kg/m^3')))
    method = constant_coefficient_liquid_method(product='crude', thermal_expansion=Q_(D('.0008'), '1/K'),
        compressibility=Q_(D('1e-9'), '1/Pa'), applicability=bounds, source='synthetic measured coefficients')
    spec = LiquidProductSpec('test', 'crude', LiquidState(Q_(D(15), 'degC'), Q_(D(101325), 'Pa')), Q_(D(800), 'kg/m^3'))
    result = c.convert(Q_(D(1), 'm^3'), 'kg', assay=spec, liquid_method=method, liquid_observed_state=state, return_metadata=True)
    assert result.quantity.magnitude < 800
    assert 'ctpl_correction' in result.conversion_path
    assert result.reference_conditions.parameters['observed_pressure'] == state.absolute_pressure


def test_generation_cannot_absorb_a_fuel_assay_or_conflicting_calorific_basis():
    process = GenerationProcess(efficiency=D('.5'), fuel_basis='lhv')
    with pytest.raises(UnsupportedConversionError):
        c.convert(Q_(1, 'MWh_th'), 'MWh_e', energy_process=process, assay=CoalAssay.api2_cif_ara())
    with pytest.raises(IncompatibleAnalyticalBasisError):
        c.convert(Q_(1, 'MWh_th'), 'MWh_e', energy_process=process, basis='hhv')


def test_semantic_wrapper_metadata_returns_conversion_result_and_requires_target():
    with pytest.raises(TypeError):
        c.convert(PhysicalQuantity(1, 'kg'))
    result = c.convert(PositionQuantity(1, 'kg'), 'g', return_metadata=True)
    assert result.quantity.magnitude == 1000


def test_active_registry_fast_path_and_audited_bridge_preserve_registry_ownership():
    reg = create_registry()
    with use_registry(reg):
        assert c.convert(reg.Quantity(D(1), 'kg'), 'g').magnitude == 1000
        result = c.convert(reg.Quantity(D(1), 'm^3'), 'kg', assay=CrudeAssay.brent(), return_metadata=True)
        assert result.quantity._REGISTRY is reg
        assert result.original_quantity._REGISTRY is reg
        assert result.quantity.magnitude > 0


def test_sensitivity_extraction_ignores_nonfinite_or_non_numeric_fields():
    @dataclass(frozen=True)
    class Model:
        invalid_number: object = D('NaN')
        invalid_quantity: object = Q_(D('NaN'), 'kg')
        label: str = 'measured'
    model = Model()
    assert c._extract_assay_base_parameters(Q_(D(1), 'kg'), model) == {'quantity': D(1)}
    for key in ('label', 'density', 'unknown'):
        assert c._perturb_assay_for_uncertainty(model, {key: D(2)}, {key: D(1)}) is model


def test_ln_gas_sensitivity_requires_independent_density_and_composition():
    for assay in (GasAssay(gcv_btu_per_scf=1000, molar_composition={'CH4': 1}), GasAssay(gcv_btu_per_scf=1000)):
        with pytest.raises((UnsupportedConversionError, MissingAssayError)):
            c._perturb_assay_for_uncertainty(assay, {'mmbtu_per_mt_lng': D(50)}, {'mmbtu_per_mt_lng': D(40)})


def test_composition_based_fuel_energy_audit_uses_measured_lhv():
    fuel = CleanFuelAssay('declared fuel', 120, 140)
    result = c.convert(Q_(D(2), 'kg'), 'MJ', assay=fuel, basis='lhv', return_metadata=True)
    assert abs(result.quantity.magnitude - D(240)) < D('1e-12')
    assert result.classification == 'composition_dependent'


def test_viscosity_reference_schema_is_validated_before_table_access(tmp_path):
    path = tmp_path / 'corrupt.json'
    path.write_text('{"schema_version": 99}', encoding='utf-8')
    with pytest.raises(ValueError, match='schema_version'):
        c._converters_viscosity_load_astm_d2161(path)


@pytest.mark.parametrize('operation', ['base', 'context_rate', 'conversion_rate'])
def test_fx_guard_rejects_a_resolver_returning_an_unregistered_currency(monkeypatch, operation):
    def malformed(code):
        return 'missing_currency' if operation == 'base' or code == 'broken' else code
    monkeypatch.setattr(c, '_normalize_currency', malformed)
    with pytest.raises(ValueError, match='Unknown'):
        if operation == 'conversion_rate':
            c.convert_currency(Q_(1, 'USD'), 'EUR', rates={'broken': 1})
        else:
            c.create_fx_context({'broken': 1})


def test_compound_quote_unit_requires_an_explicit_currency_factor():
    from commodex.core.units import registry as r
    class Rollback(Exception):
        pass
    with pytest.raises(Rollback):
        with r._registry_transaction():
            r.register_commodity_unit('compound_quote_fixture = USD / kilogram')
            with pytest.raises(ValueError, match='standalone numerator currency'):
                c._split_ratio_units(Q_(1, 'compound_quote_fixture'))
            raise Rollback()
