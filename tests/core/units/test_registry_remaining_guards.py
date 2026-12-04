"""Registry bootstrap guards and detection of corrupted integrity baselines."""
from decimal import Decimal as D

import pint
import pytest

from commodex.core.units import registry as r
from commodex.core.units.exceptions import RegistryFrozenError


def test_registry_selection_requires_a_registry():
    with pytest.raises(ValueError, match='valid identifier'):
        r._validate_identifier_token('', label='unit')
    with pytest.raises(TypeError):
        with r.use_registry(None):
            pass


def test_bootstrap_alias_helpers_ignore_empty_and_invalid_identifiers(monkeypatch):
    minor, denominator = {}, {}
    monkeypatch.setattr(r, 'minor_mapping', minor)
    monkeypatch.setattr(r, 'irregular_denominators', denominator)
    r._register_minor_unit_definition('')
    r._register_minor_unit_definition('testminor = .1 * USD = = bad/alias')
    r._register_commodity_denominator_definition('')
    r._register_commodity_denominator_definition('bad/name = kilogram')
    assert minor == {'testminor': 'testminor'}
    assert denominator == {}


@pytest.mark.parametrize('definition', ['@alias kilogram = duplicatealias = duplicatealias',
                                         'zero_divisor = kilogram / 0'])
def test_definition_rejects_duplicate_aliases_and_zero_division(definition):
    with pytest.raises(ValueError):
        r.validate_unit_definition(definition)


@pytest.mark.parametrize('expression', [None, 'kilogram.foo', 'kilogram**1.5'])
def test_expression_validator_rejects_attribute_or_fractional_exponents(expression):
    with pytest.raises((TypeError, ValueError)):
        r._validate_sanitized_unit_expression(expression)


def test_isolated_currency_registration_preserves_local_subunits_and_quote_aliases():
    reg = r.create_registry(commodities=['test_package = 5 * kilogram = testpack'])
    r.register_currency('TESTMONEY', decimals=3, aliases=('testcurrency',),
        sub_units={'testminor': '.01 * TESTMONEY'}, quote_aliases={'testquote': 'TESTMONEY / testpack'}, registry=reg)
    r.register_commodity_unit('test_bale = 12 * kilogram = testbale',
                             quote_aliases={'balequote': 'TESTMONEY / test_bale'}, registry=reg)
    assert reg.Quantity(1, 'testminor').to('TESTMONEY').magnitude == .01
    assert r.parse_unit('testquote', registry=reg) == reg.TESTMONEY / reg.testpack
    assert r.parse_unit('balequote', registry=reg) == reg.TESTMONEY / reg.test_bale
    for operation in (lambda: r.register_currency('TESTMONEY', decimals=2, registry=reg),
                      lambda: r.register_currency('BADSUB', decimals=2, sub_units={'badsub': 1}, registry=reg)):
        with pytest.raises(ValueError):
            operation()
    r.freeze_registry(registry=reg)
    with pytest.raises(RegistryFrozenError):
        r._check_frozen(reg)


def test_quantity_payload_rejects_non_scalar_and_unregistered_quote_currency(monkeypatch):
    with pytest.raises(TypeError):
        r.quantity_to_dict(r.Q_([1, 2], 'kg'))
    with pytest.raises(ValueError):
        r.decompose_quote('USD * meter / second')
    monkeypatch.setattr(r, '_CURRENCY_CANONICAL_CODES', {})
    monkeypatch.setattr(r, 'sanitize_unit_string', lambda *a, **kw: 'USD / kilogram')
    with pytest.raises(ValueError, match='not registered'):
        r.decompose_quote('USD / kilogram')


@pytest.mark.parametrize('corruption,match', [('scale', 'Petroleum barrel'), ('currency', 'USD converted'),
    ('heat_rate', 'Heat rate must retain'), ('carbon', 'Carbon intensity must have')])
def test_integrity_audit_identifies_corrupted_numerical_and_semantic_baselines(monkeypatch, corruption, match):
    original = r.ureg.Quantity
    def construct(value, units=None, *args, **kwargs):
        if corruption == 'scale' and units == 'bbl':
            return original(1, 'gallon')
        if corruption == 'currency' and units == 'USD':
            return original(value, 'EUR')
        if corruption == 'heat_rate' and units == 'MMBtu_th / MWh_e':
            return original(value, 'kg')
        if corruption == 'carbon' and units == 'CI':
            return original(value, 'kg')
        return original(value, units, *args, **kwargs)
    monkeypatch.setattr(r.ureg, 'Quantity', construct)
    with pytest.raises(AssertionError, match=match):
        r.verify_registry_integrity()


def test_integrity_audit_rejects_a_corrupted_cached_quote(monkeypatch):
    monkeypatch.setattr(r, '_QUOTE_REPLACEMENTS', {'corrupt': 'unit_that_does_not_exist'})
    with pytest.raises(AssertionError, match='Invalid cached quote'):
        r.verify_registry_integrity()
