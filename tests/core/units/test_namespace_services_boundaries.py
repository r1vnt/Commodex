"""Tenant isolation, identifier disambiguation and dimension service contracts."""
from dataclasses import replace
from typing import Literal

import pytest

from commodex.core.units import config as c, identifiers as i, dimensions as d, context, serialisation as s
from commodex.core.units.composition import MaterialProperties
from commodex.core.units.registry import Q_, is_registry_frozen


def test_tenant_creation_parse_and_directory_failures():
    with pytest.raises(TypeError, match='UnitRegistry'):
        c.DeskTenant('invalid', object())
    manager = c.DeskTenantManager()
    frozen = c.DeskTenant.from_config('frozen')
    unfrozen = c.DeskTenant.from_config('unfrozen', freeze_after_load=False)
    custom = c.DeskTenant.from_config('custom', {'currencies': [{'code': 'ABC', 'symbols': ['ABC$']}],
                                               'commodities': [{'definition': 'customparcel = 25 * kilogram'}]},
                                    freeze_after_load=False)
    assert is_registry_frozen(registry=frozen.registry) is True
    assert is_registry_frozen(registry=unfrozen.registry) is False
    assert custom.parse_unit('customparcel') == custom.registry.customparcel
    assert custom.Q_(2, 'customparcel').to('kg').magnitude == 50
    assert custom.Q_(2, 'ABC').magnitude == 2
    with pytest.raises(TypeError, match='DeskTenant'):
        manager.register_tenant(None)
    manager.register_tenant(frozen)
    with pytest.raises(ValueError, match='already registered'):
        manager.register_tenant(frozen)
    assert manager.register_tenant(frozen, overwrite=True) is frozen
    with pytest.raises(KeyError, match='Unknown'):
        manager.unregister('missing')


@pytest.mark.parametrize('compute', [i.compute_isin_check_digit, i.compute_figi_check_digit])
def test_check_digit_stems_require_text(compute):
    with pytest.raises(TypeError):
        compute(123)


def record(**options):
    return i.CommodityIdentifierRecord('test', 'test', 'energy', 'kg', **options)


def test_identifier_catalog_explicit_invalid_schemes_and_duplicate_crosswalk_values():
    with pytest.raises(ValueError, match='vowels'):
        i.compute_figi_check_digit('BBG0000000A')
    for codes in ({' ': ('x',)}, {'vendor': (' ',)}):
        with pytest.raises(ValueError):
            record(vendor_codes=codes)
    item = record(hs_codes=('2709.00',), vendor_codes={'a': ('same',), 'b': ('same',)})
    catalog = i.CommodityIdentifierCatalog([item, replace(item, commodity_id='other')])
    assert catalog.records == (item, catalog.get('other'))
    with pytest.raises(KeyError):
        catalog.get('missing')
    for scheme in ('isin', 'figi', 'hs'):
        with pytest.raises(ValueError):
            catalog.resolve('invalid', scheme=scheme)
    assert catalog.crosswalk('2709.00', 'vendor', source_scheme='hs') == ('same',)
    with pytest.raises(KeyError):
        catalog.resolve('test', scheme='vendor')
    with pytest.raises(KeyError):
        catalog.resolve('test', scheme=object())


def test_dimension_and_material_context_reject_semantic_shortcuts():
    with pytest.raises(TypeError):
        d.physical_quantity(1, role='thermal')
    with pytest.raises(ValueError, match='physical arithmetic'):
        d.restore(Q_(1, 'MWh_th'), 'MWh_th', role='thermal')
    with pytest.raises(ValueError, match='energy or power'):
        d.typed_unit(Q_(1, 'kg'), 'thermal')
    with pytest.raises(TypeError):
        context.create_material_context(None)
    with pytest.raises(ValueError, match='purity'):
        context.create_material_context(MaterialProperties(molar_mass=Q_(1, 'kg/mol')), active_only=True)


def test_serialisation_schema_preserves_literal_and_integer_constraints():
    assert s._annotation_to_schema(Literal['a', 'b'], 'kind') == {'enum': ['a', 'b']}
    assert s._annotation_to_schema(int, 'count') == {'type': 'integer'}
    assert 'schema_version' not in s.quantity_json_schema(include_metadata=False)['properties']
