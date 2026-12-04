"""Conversion dispatcher failure boundaries and independent bulk/quote factors."""
from dataclasses import dataclass
from decimal import Decimal as D
from types import SimpleNamespace

import pint
import pytest

from commodex.core.units import conversions as c, introspection as i
from commodex.core.units.registry import Q_, ureg
from commodex.core.units.composition import MaterialComposition, MaterialProperties
from commodex.core.units.assays.metals.ores import OreAssay
from commodex.core.units.assays.energy.natural_gas import GasAssay
from commodex.core.units.exceptions import MissingAssayError, UnsupportedConversionError, IncompatibleCommodityError


@pytest.mark.parametrize('function,key', [(c.convert_actual_to_standard_gas_volume, 'target_standard'),
                                         (c.convert_standard_to_actual_gas_volume, 'source_standard')])
def test_compatibility_gas_conversion_rejects_unknown_reference_states(function, key):
    with pytest.raises(ValueError, match='Unknown'):
        function(Q_(1, 'm^3'), Q_(100, 'kpaa'), Q_(300, 'K'), **{key: 'missing'}, z_actual=1, z_standard=1)


@pytest.mark.parametrize('function', [c.convert_actual_to_standard_gas_volume, c.convert_standard_to_actual_gas_volume])
@pytest.mark.parametrize('temperature', [0, float('nan'), float('inf')])
def test_compatibility_gas_conversion_rejects_nonphysical_absolute_temperature(function, temperature):
    with pytest.raises(ValueError):
        function(Q_(1, 'm^3'), Q_(100, 'kpaa'), Q_(temperature, 'K'), z_actual=1, z_standard=1)


def test_local_conversion_helpers_validate_scalar_domains():
    with pytest.raises(ValueError):
        c._viscosity_blending_number(.2)
    with pytest.raises(TypeError):
        c._absolute_reference_temperature(300, 'temperature')
    with pytest.raises(ValueError):
        c.create_gas_heating_context(GasAssay(gcv_btu_per_scf=1000), basis='invalid')
    with pytest.raises(ValueError):
        c._ore_multiply(D('NaN'), D(1))
    with pytest.raises(ValueError):
        c._classify_pressure_datum(ureg.psig ** 2)
    with pytest.raises(ValueError, match='numeric range'):
        c.convert_pressure(Q_(1e308, 'pag'), 'paa', p_atm=1e308)
    assert c.convert_pressure(Q_(D(0), 'barg'), 'bara', atmospheric_pressure=Q_(D(1), 'bara')).magnitude == 1


@pytest.mark.parametrize('function,args', [
    (c.convert_wet_to_dry_mass, (1, D('.1'))),
    (c.convert_dry_to_wet_mass, (1, D('.1'))),
    (c.convert_ore_moisture_price, (1, 'dmt', D('.1'))),
    (c.extract_contained_metal, (1, D('.5'))),
    (c.extract_dry_mass_from_contained, (1, D('.5'))),
])
def test_ore_helpers_require_quantities(function, args):
    with pytest.raises(TypeError):
        function(*args)


def test_bulk_dispatcher_composition_basis_and_missing_grade_errors():
    ore = OreAssay.iron_ore_62fe()
    with pytest.raises(IncompatibleCommodityError):
        c.convert_bulk_ore(Q_(1, 'dmt'), 'contained_metal_tonne', assay=ore, component='Cu')
    with pytest.raises(TypeError):
        c.convert_bulk_ore(Q_(1, 'dmt'), 'wmt', assay=object())
    with pytest.raises(MissingAssayError, match='Missing dry-basis grade'):
        c.convert_bulk_ore(Q_(1, 'dmt'), 'contained_metal_tonne', assay=MaterialProperties())
    for basis, metadata in [('dry_ash_free', {'ash_fraction': D('.2')}),
                            ('as_received', {'moisture_fraction': D('.1')}),
                            ('as_received', {})]:
        composition = MaterialComposition(components={'Fe': D('.5')}, basis=basis, **metadata)
        result = c.convert_bulk_ore(Q_(D(1), 'dmt'), 'contained_metal_tonne', assay=composition, grade=D('.3'))
        expected = {'dry_ash_free': D('.4')}.get(basis, D('.5') / D('.9')) if metadata else D('.3')
        assert abs(result.magnitude - expected) < D('1e-26')


def test_quote_context_protocol_rejects_missing_or_invalid_assay_contexts():
    arguments = dict(assay=None, crude_assay=None, gas_assay=None, gas_basis='gcv', energy_basis='lhv',
                     product='oil', active_only=None)
    with pytest.raises(MissingAssayError):
        c._build_quote_contexts(**arguments)
    for assay in (object(), SimpleNamespace(as_context=lambda **kw: None)):
        arguments['assay'] = assay
        with pytest.raises(TypeError):
            c._build_quote_contexts(**arguments)
    with pytest.raises(ValueError, match='currencies'):
        c._convert_price_quantity(Q_(1, 'USD/kg'), ureg.EUR / ureg.kg)
    ctx = pint.Context()
    ctx.add_transformation('[length] ** 3', '[mass]', lambda reg, q: q * Q_(D(800), 'kg/m^3'))
    assert c._convert_price_quantity(Q_(D(80), 'USD/m^3'), ureg.USD / ureg.kg, ctx=ctx).magnitude == D('.1')


def test_dataclass_sensitivity_aliases_preserve_declared_types_and_units():
    @dataclass(frozen=True)
    class Model:
        density_kg_per_m3: object
        grade_pct: object = 50.
    for value in (D(800), 800., Q_(D(800), 'kg/m^3')):
        model = Model(value)
        result = c._perturb_assay_for_uncertainty(model, {'density': D(900)}, {'density': D(800)})
        actual = result.density_kg_per_m3
        assert (actual.magnitude if isinstance(actual, pint.Quantity) else actual) == 900
        assert type(actual) is type(value)
    model = Model(800.)
    assert c._perturb_assay_for_uncertainty(model, {'grade': D(60)}, {'grade': D(50)}).grade_pct == 60


@pytest.mark.parametrize('source,target', [('psia', 'kpaa'), ('J', 'MWh_th'), ('kg', 'mol')])
def test_metadata_discovery_retains_noop_and_nontrivial_dimensional_routes(source, target):
    result = i.discover_required_metadata(source, target)
    if source == 'kg':
        assert result[0].parameter == 'assay'
    else:
        assert result == ()
