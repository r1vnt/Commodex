"""Formatting, classification, parsing and isolated context boundary contracts."""
from decimal import Decimal as D
import pint
import pytest
from commodex.core.units import registry as r
from commodex.core.units.exceptions import RegistryFrozenError


@pytest.mark.parametrize('unit,expected',[('USD/oil_barrel','$12.34/bbl'),
    ('USD_cent/gallon','12.34 c/gal'),('GBP/megawatt_hour','£12.34/MWh'),
    ('EUR/megawatt_hour','€12.34/MWh')])
def test_market_price_formatting_preserves_currency_prefix_or_minor_unit_suffix(unit,expected):
    assert r.format_quantity(r.Q_(D('12.345'),unit),precision=2)==expected


def test_standard_canonical_and_unknown_market_formats_preserve_original_magnitude():
    quantity=r.Q_(D('12.345'),'kg')
    assert r.format_quantity(quantity,style='standard',precision=2)=='12.34 kilogram'
    assert r.format_quantity(quantity,style='canonical')=='12.345 kilogram'
    assert r.format_quantity(quantity,style='market')==r.format_quantity(quantity,style='standard')


@pytest.mark.parametrize('kind,unit,expected',[
    ('is_currency','USD',True),('is_currency','kg',False),
    ('is_commodity_price','USD/kg',True),('is_commodity_price','USD/EUR',False),
    ('is_flow_rate','kg/hour',True),('is_flow_rate','USD/hour',False),
])
def test_quantity_classification_uses_currency_and_physical_dimensions(kind,unit,expected):
    assert getattr(r,kind)(r.Q_(1,unit)) is expected
    assert getattr(r,kind)(object()) is False


def test_unit_enforcement_and_dimensionality_accept_registry_units_or_quantities():
    quantity=r.Q_(D(2),'kg')
    assert r.validate_dimensionality(quantity,r.ureg.kg)
    assert r.validate_dimensionality(quantity,r.Q_(1,'kg'))
    assert r.validate_dimensionality(quantity,'kg')
    assert not r.validate_dimensionality(quantity,'m')
    assert r.ensure_unit(quantity,'g').magnitude==2000
    assert r.ensure_unit(quantity,r.ureg.g).magnitude==2000
    for function,args in ((r.ensure_unit,(2,'kg')),(r.validate_dimensionality,(2,'kg'))):
        with pytest.raises(TypeError): function(*args)
    assert r.Q_(1,'kg').is_compatible_with(r.Q_(2,'g'))
    assert r.Q_(1,'dimensionless').is_compatible_with(1)


def test_foreign_registry_compatibility_errors_are_not_silently_swallowed():
    foreign=pint.UnitRegistry()
    with pytest.raises(r.ForeignRegistryError): r.are_convertible(foreign.kg,r.ureg.kg)
    assert not r.are_convertible(object(),'kg')


def test_bare_numeric_accounting_negatives_and_minor_currency_prefixes():
    assert r.parse_quantity(12).magnitude==12
    assert r.parse_quantity(12).dimensionless
    assert r.parse_quantity('(12) kg')==r.Q_(D(-12),'kg')
    with pytest.raises(TypeError): r.parse_quantity(r.Q_(1,'kg'))
    assert r.parse_unit('p/second')==r.ureg.GBP_penny/r.ureg.second
    assert r.parse_unit('c/second')==r.ureg.USD_cent/r.ureg.second
    assert r.parse_unit('cents/second')==r.ureg.USD_cent/r.ureg.second
    assert r._resolve_quote_expression('¥/kg')=='JPY / kilogram'
    assert r._resolve_quote_expression('unused_minor/kg') is None
    assert r._resolve_quote_expression('USD/unknown_valid_identifier') is None


@pytest.mark.parametrize('value',[object(),complex(1,2),[],{},r.Q_(1,'kg')])
def test_scalar_parser_rejects_unsupported_numeric_types_without_decimal_exception_leaks(value):
    with pytest.raises(TypeError): r.parse_quantity(value)


def test_scalar_parser_reports_unrepresentable_real_inputs_consistently():
    from fractions import Fraction
    with pytest.raises(ValueError,match='numeric magnitude'):
        r.parse_quantity(Fraction(1,3))


def test_nested_isolated_contexts_inherit_defaults_and_frozen_redefinitions_are_rejected():
    isolated=r._new_registry()
    context=pint.Context('scale_defaults',defaults={'scale':2})
    context.add_transformation('[length]','[time]',lambda registry,q,scale: registry.Quantity(q.magnitude*scale,'second'))
    with isolated.context(context,scale=3):
        with isolated.context(context):
            assert isolated.Quantity(1,'m').to('s').magnitude==3
    redefinition=pint.Context('redefinition')
    redefinition.redefine('inch = 2.5 * centimeter')
    isolated.__dict__['_sealed']=True
    with pytest.raises(RegistryFrozenError):
        with isolated.context(redefinition): pass
