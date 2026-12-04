"""Registry fallback, isolation and rendering boundary contracts."""
import pytest
import pint
from inspect import getattr_static
from commodex.core.units import registry as r
from commodex.core.units.exceptions import AmbiguousUnitError


def test_denominator_alias_registration_preserves_megatonne_case(monkeypatch):
    mapping = {'mt': 'tonne'}
    monkeypatch.setattr(r, 'irregular_denominators', mapping)
    r._register_denominator_alias('Mt', 'megatonne')
    r._register_denominator_alias('BBL', 'oil_barrel')
    assert mapping == {'mt': 'tonne', 'Mt': 'megatonne', 'BBL': 'oil_barrel', 'bbl': 'oil_barrel'}


def test_quote_resolution_yen_fallback_without_symbol_cache(monkeypatch):
    monkeypatch.setattr(r, 'CURRENCY_SYMBOL_TO_CODE', dict(r.CURRENCY_SYMBOL_TO_CODE))
    r.CURRENCY_SYMBOL_TO_CODE.pop('\u00a5', None)
    assert r._resolve_quote_expression('\u00a5/kg') == 'JPY / kilogram'


def test_definition_reserved_names_duplicate_aliases_and_underflow():
    with pytest.raises(AmbiguousUnitError):
        r._validate_identifier_token('ppt', label='fixture')
    # A reserved currency spelling remains protected even when it is not a
    # currently installed Pint unit in the supplied registry.
    assert 'uSd' not in r.ureg._units
    with pytest.raises(pint.errors.RedefinitionError):
        r._check_token_collision('uSd', r.ureg)
    with pytest.raises(ValueError, match='Duplicate'):
        r.validate_unit_definition('@alias kilogram = repeatedalias = repeatedalias', allow_alias_directive=True)
    with pytest.raises(ValueError, match='Division by zero'):
        r.validate_unit_definition('underflow_fixture = kilogram / (1e-30**12)')


def test_sanitizer_prefixes_and_post_symbol_aliases_remain_isolated(monkeypatch):
    local = r.create_registry(commodities=['registry_final_package = 5 * kilogram = registry_final_alias'])
    assert r.sanitize_unit_string('registry_final_alias / second', registry=local) == 'registry_final_package / second'
    monkeypatch.setattr(local, '_quote_replacements', {'USD/kg': 'USD / kilogram'})
    assert r.sanitize_unit_string('$/kg', default_currency='USD', registry=local) == 'USD / kilogram'
    monkeypatch.setattr(r, '_QUOTE_REPLACEMENTS', {'USD/g': 'USD / gram'})
    assert r.sanitize_unit_string('$/g', default_currency='USD') == 'USD / gram'
    for prefix, expected in (('p/', 'GBP_penny'), ('c/', 'USD_cent'), ('cents/', 'USD_cent')):
        normalized = r.sanitize_unit_string(prefix + 'kilogram', default_currency='USD')
        assert r.ureg.Unit(normalized) == r.ureg.Unit(expected + '/kilogram')
    assert r.sanitize_unit_string('USD/kg', registry=local) == 'USD / kilogram'


def test_parser_reports_registry_type_error_and_preserves_foreign_registry_error(monkeypatch):
    local = r.create_registry()
    def fail_unit(*args):
        raise TypeError('malformed backend unit')
    monkeypatch.setattr(local, 'Unit', fail_unit)
    with pytest.raises(ValueError, match='Invalid unit expression'):
        r.parse_unit('kilogram', registry=local)
    def foreign(*args, **kwargs):
        raise r.ForeignRegistryError('foreign parse result')
    monkeypatch.setattr(r, 'parse_unit', foreign)
    with pytest.raises(r.ForeignRegistryError):
        r.are_convertible('kg', 'g')


def test_latex_whole_ratios_powered_ratios_and_zero_factors():
    whole = r._format_quantity_latex(r.Q_(1, 'MMBtu_it / megawatt_hour'), '1')
    assert r'\frac{\mathrm{MMBtu}}{\mathrm{MWh}}' in whole
    powered = r._format_quantity_latex(r.Q_(1, 'heat_rate_us ** 2'), '1')
    assert r'\left(\frac{\mathrm{Btu}}{\mathrm{kWh}}\right)^{2}' in powered
    # Pint's UnitsContainer permits an explicit zero exponent when built from
    # a low-level tuple; the formatter must omit that identity factor.
    zero = r.ureg.Quantity.from_tuple((1, (('meter', 0),)))
    assert r._format_quantity_latex(zero, '1') == '1'


def test_integrity_detects_reference_volume_dimension_corruption(monkeypatch):
    unit_type = r.ureg.Unit
    original = getattr_static(unit_type, 'dimensionality')
    wrong_dimension = r.ureg.Unit('meter**3').dimensionality
    def corrupted(unit):
        if str(unit) == 'm3_20C_101325kPa_dry':
            return wrong_dimension
        return original.__get__(unit, type(unit))
    monkeypatch.setattr(unit_type, 'dimensionality', property(corrupted))
    with pytest.raises(AssertionError, match='Gas reference dimensional isolation'):
        r.verify_registry_integrity()
