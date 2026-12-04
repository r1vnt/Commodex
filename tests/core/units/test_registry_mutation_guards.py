"""All metadata mutation APIs obey freezing and preserve dictionary semantics."""
import commodex.core.units.registry as _domain_registry
import pytest
import pint
from commodex.core.units import registry as r


@pytest.mark.parametrize('cls', [_domain_registry._FreezableDict, _domain_registry.QuoteReplacementsMap])
def test_dictionary_mutators_preserve_results_before_freezing(cls, monkeypatch):
    monkeypatch.setattr(r, '_REGISTRY_FROZEN', False)
    mapping = cls({'a': 1, 'b': 2})
    mapping['c'] = 3
    del mapping['a']
    assert mapping.pop('b') == 2
    assert mapping.popitem() == ('c', 3)
    mapping.update({'d': 4})
    assert mapping.setdefault('d', 5) == 4
    assert mapping.setdefault('e', 5) == 5
    mapping.clear()
    assert dict(mapping) == {}
    mapping._restore({'x': 6})
    assert dict(mapping) == {'x': 6}


@pytest.mark.parametrize('cls', [_domain_registry._FreezableDict, _domain_registry.QuoteReplacementsMap])
@pytest.mark.parametrize('operation', ['set', 'delete', 'pop', 'popitem', 'clear', 'update', 'setdefault'])
def test_all_dictionary_writes_are_rejected_when_frozen(cls, operation, monkeypatch):
    mapping = cls({'a': 1})
    monkeypatch.setattr(r, '_REGISTRY_FROZEN', True)
    with pytest.raises(RuntimeError):
        if operation == 'set': mapping['b'] = 2
        elif operation == 'delete': del mapping['a']
        elif operation == 'pop': mapping.pop('a')
        elif operation == 'popitem': mapping.popitem()
        elif operation == 'clear': mapping.clear()
        elif operation == 'update': mapping.update({'b': 2})
        else: mapping.setdefault('b', 2)
    assert mapping.setdefault('a', 2) == 1
    assert dict(mapping) == {'a': 1}


def test_quote_cache_frozen_lookup_never_publishes_new_entries(monkeypatch):
    mapping = _domain_registry.QuoteReplacementsMap({'USD/kg': 'USD / kilogram'})
    assert 'USD/kg' in mapping
    assert mapping.__missing__('USD/kg') == 'USD / kilogram'
    monkeypatch.setattr(r, '_REGISTRY_FROZEN', True)
    assert mapping['USD per kg'] == 'USD / kilogram'
    assert dict(mapping) == {'USD/kg': 'USD / kilogram'}
    assert 123 not in mapping
    assert 'missing_quote' not in mapping
    assert mapping.get('missing_quote', 'sentinel') == 'sentinel'


@pytest.fixture
def registry():
    with _domain_registry.sandbox_registry() as instance:
        yield instance


def test_guarded_registry_attribute_and_context_mutation_contract(registry):
    registry.transient = 1
    del registry.transient
    context = pint.Context('test-empty')
    registry.add_context(context)
    registry.enable_contexts('test-empty')
    registry.disable_contexts()
    registry.remove_context('test-empty')
    with pytest.raises(TypeError): registry._prepare_contexts([object()], {})
    with pytest.raises(TypeError): registry.define(object())
    with pytest.raises(ValueError): registry.load_definitions('external.txt')
    with pytest.raises(ValueError): registry.load_definitions([123])
    registry.load_definitions(['', '  ', 'guarded_parcel = +2 * kg'])
    assert registry.Quantity(2, 'guarded_parcel').to('kg').magnitude == 4
    assert _domain_registry.get_registry_snapshot(registry).custom_registrations == ('guarded_parcel = +2 * kg',)
    # Exercise freeze on an isolated registry, keeping the application singleton intact.
    object.__setattr__(registry, '_sealed', True)
    with pytest.raises(RuntimeError): registry.transient = 1
    with pytest.raises(RuntimeError): del registry.transient
    with pytest.raises(RuntimeError): registry._mutable()
    with pytest.raises(RuntimeError): type(registry)._active_ctx.fset(registry, None)
    assert _domain_registry.get_registry_snapshot(registry).is_frozen


@pytest.mark.parametrize('definition', [
    None, '', 'x'*257, 'test_unit = kg\x7f', 'test_unit = kg # comment', 'test_unit = kg; offset: 1',
    'test_unit = @kg', 'test_unit = kg = ', 'test-unit = kg', 'for = kg', '_test_unit = kg',
    'test_unit = True * kg', 'test_unit = -2 * kg', 'test_unit = 0 * kg', 'test_unit = 1e31 * kg',
    'test_unit = kg + m', 'test_unit = missing_identifier', 'test_unit = _secret',
    'test_unit = kg ** 0', 'test_unit = kg ** 13', 'test_unit = kg ** 1.5', 'test_unit = kg ** True',
    'test_unit = 2', 'test_unit = (1e-30 * 1e-30) * kg', 'test_unit = 1e30 * 1e30 * kg',
    'test_unit = kg **', 'test_unit = kg = repeated = repeated',
])
def test_definition_grammar_rejects_untrusted_or_unsafe_expressions(definition):
    with pytest.raises(ValueError): _domain_registry.validate_unit_definition(definition)


@pytest.mark.parametrize('definition', ['@alias', '@alias kg', '@alias kg =', '@alias missing_identifier = brand_new_alias',
                                      '@alias kg = brand_new_alias = brand_new_alias'])
def test_alias_directives_require_complete_known_unique_identifiers(definition):
    with pytest.raises((ValueError, pint.UndefinedUnitError)):
        _domain_registry.validate_unit_definition(definition, allow_alias_directive=True)


def test_allowed_algebra_and_explicit_dimension_contracts():
    assert _domain_registry.validate_unit_definition('guarded_test = (+2 * kg) / m ** +2 = _ = guarded_alias') == ('guarded_test', '(+2 * kg) / m ** +2', ('guarded_alias',))
    assert _domain_registry.validate_unit_definition('guarded_test = kg / m ** -2')[0] == 'guarded_test'
    assert _domain_registry.validate_unit_definition('@alias kilogram = guarded_alias', allow_alias_directive=True) == ('kilogram', 'kilogram', ('guarded_alias',))
    assert _domain_registry.validate_unit_definition('guarded_test = [declared_test_dimension]', allow_new_dimension=True)[1] == '[declared_test_dimension]'
    with pytest.raises(ValueError): _domain_registry.validate_unit_definition('guarded_test = [bad-dimension]', allow_new_dimension=True)
    with pytest.raises(ValueError): _domain_registry.validate_unit_definition('guarded_test = [currency_FAKE]', allow_new_dimension=True)


def test_registry_hash_fallback_and_contract_failures(registry):
    object.__setattr__(registry, '_definition_hash', '')
    assert _domain_registry.get_registry_definition_hash(registry) == _domain_registry.BASELINE_DEFINITION_HASH
    assert _domain_registry.check_registry_compatibility(registry=registry, required_units={'kg': '[mass]'})
    for required in ({'missing_identifier': '[mass]'}, {'kg': '[length]'}, ['missing_identifier']):
        with pytest.raises(_domain_registry.RegistryCompatibilityError):
            _domain_registry.assert_registry_compatible(registry=registry, required_units=required)
    assert not _domain_registry.check_registry_compatibility(expected_schema_version=-1)
