"""Desk registrations publish complete currency/commodity metadata atomically."""
import commodex.core.units.registry as _domain_registry
from decimal import Decimal as D
import pytest
import pint
import commodex.core.units as u
from commodex.core.units import registry as r


@pytest.fixture
def rollback():
    class Restore(Exception): pass
    try:
        with _domain_registry._registry_transaction():
            yield
            raise Restore()
    except Restore:
        pass


def test_currency_subunits_symbols_aliases_and_quotes_are_published_together(rollback):
    _domain_registry.register_currency('TESTCOVERAGE',decimals=4,symbols=('¤¤',),aliases=('coverage_credit',),
        sub_units={'coverage_cent':'0.01 * TESTCOVERAGE = coverage_sub'},
        quote_aliases={'COV/kg':'TESTCOVERAGE / kilogram'})
    assert _domain_registry.parse_quantity('¤¤2').units == r.ureg.TESTCOVERAGE
    assert _domain_registry.parse_quantity(2,'COV/kg').units == _domain_registry.ureg.TESTCOVERAGE/_domain_registry.ureg.kg
    assert _domain_registry.Q_(D(1),'coverage_sub').to('TESTCOVERAGE').magnitude == D('.01')
    assert _domain_registry.CURRENCY_MINOR_DIGITS['TESTCOVERAGE'] == _domain_registry.CURRENCY_MINOR_DIGITS['coverage_credit'] == 4
    assert _domain_registry._CURRENCY_CANONICAL_CODES['COVERAGE_CREDIT'] == 'TESTCOVERAGE'


def test_commodity_aliases_and_screen_quotes_beat_prefix_interpretation(rollback):
    _domain_registry.register_commodity_unit('coverage_package = 3 * kilogram = _ = coverage_pack_alias',
                             quote_aliases={'$/coverage_pack':'USD / coverage_package'})
    assert _domain_registry.parse_quantity('2 coverage_pack_alias').to('kg').magnitude == 6
    assert _domain_registry.parse_quantity('2 $/coverage_pack').units == _domain_registry.ureg.USD/_domain_registry.ureg.coverage_package


@pytest.mark.parametrize('code,options', [('',{}),('bad code',{}),('TESTFAIL',{'decimals':True}),
    ('TESTFAIL',{'decimals':-1}),('TESTFAIL',{'decimals':1.5}),('TESTFAIL',{'symbols':('',)}),
    ('TESTFAIL',{'symbols':('bad symbol',)}),('TESTFAIL',{'symbols':('ABC',)}),
    ('TESTFAIL',{'symbols':('¤1',)}),('TESTFAIL',{'symbols':('$',)}),
    ('USD',{}),('TESTFAIL',{'sub_units':{1:'1 * TESTFAIL'}}),
    ('TESTFAIL',{'sub_units':{'test_fail_minor':1}}),
    ('TESTFAIL',{'quote_aliases':{'bad\nquote':'TESTFAIL/kg'}}),
    ('TESTFAIL',{'quote_aliases':{'FAIL/kg':'missing_unit/kg'}}),
])
def test_failed_currency_registration_leaves_no_definitions_or_metadata(code,options,rollback):
    before = _domain_registry.get_registry_snapshot()
    with pytest.raises((ValueError,pint.PintError)):
        _domain_registry.register_currency(code,**{'decimals':2,**options})
    assert _domain_registry.get_registry_snapshot() == before
    assert 'TESTFAIL' not in _domain_registry._CURRENCY_CANONICAL_CODES


@pytest.mark.parametrize('definition', ['',None,1])
def test_commodity_registration_requires_a_definition_string(definition):
    with pytest.raises(ValueError): _domain_registry.register_commodity_unit(definition)


def test_currency_symbol_unknown_and_hint_conflicts_do_not_resolve_silently():
    with pytest.raises(ValueError): _domain_registry._resolve_currency_symbol('unknown-symbol',None)
    with pytest.raises(ValueError): _domain_registry._resolve_currency_symbol('$','UNKNOWN')
    with pytest.raises(ValueError): _domain_registry._resolve_currency_symbol('£','USD')


def test_metadata_mutation_by_in_place_union_obeys_freezing(monkeypatch):
    for cls in (_domain_registry._FreezableDict,_domain_registry.QuoteReplacementsMap):
        mapping = cls({'a':1})
        mapping |= {'b':2}
        assert dict(mapping) == {'a':1,'b':2}
        monkeypatch.setattr(r,'_REGISTRY_FROZEN',True)
        with pytest.raises(RuntimeError): mapping |= {'c':3}
        assert dict(mapping) == {'a':1,'b':2}
        monkeypatch.setattr(r,'_REGISTRY_FROZEN',False)
