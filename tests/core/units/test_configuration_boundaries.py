"""Configuration load failures and freeze publication remain atomic."""
import commodex.core.units.registry as _domain_registry
import sys
import pytest
import commodex.core.units as u
from commodex.core.units.registry import _registry_transaction as _registry_transaction


def test_configuration_missing_unknown_and_nonmapping_files(tmp_path):
    with pytest.raises(FileNotFoundError): u.load_desk_config(tmp_path/'missing.json')
    other = tmp_path/'desk.txt'
    other.write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError): u.load_desk_config(other)
    other = tmp_path/'desk.json'
    other.write_text('[]',encoding='utf-8')
    with pytest.raises(ValueError): u.load_desk_config(other)


def test_yaml_absence_has_an_actionable_error(tmp_path,monkeypatch):
    source = tmp_path/'desk.yaml'
    source.write_text('currencies: []',encoding='utf-8')
    monkeypatch.setitem(sys.modules,'yaml',None)
    with pytest.raises(ImportError,match='PyYAML'): u.load_desk_config(source)


def test_configuration_publishes_a_frozen_complete_registry_then_rolls_back():
    before = _domain_registry.get_registry_snapshot()
    class RestoreState(Exception): pass
    with pytest.raises(RestoreState):
        with _registry_transaction():
            u.load_desk_config({'currencies':[{'code':'TESTGUARD','decimals':4}],
                               'commodities':[{'definition':'configuration_guard_parcel = 3 * kilogram'}]})
            assert u.is_registry_frozen()
            assert u.Q_(2,'configuration_guard_parcel').to('kg').magnitude == 6
            assert _domain_registry.CURRENCY_MINOR_DIGITS['TESTGUARD'] == 4
            raise RestoreState()
    after = _domain_registry.get_registry_snapshot()
    assert before.definition_hash == after.definition_hash
    assert before.is_frozen == after.is_frozen
