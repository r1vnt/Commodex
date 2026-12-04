"""Corrupt, incomplete and historical catalogues fail closed."""
import commodex.core.units.standards as _domain_standards
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
import hashlib
import json
import pytest
import commodex.core.units as u
from commodex.core.units import standards as s


@pytest.mark.parametrize('value', [None, 1, '.', '..', '../escape', 'a/b', 'a\\b', 'a\n'])
def test_catalogue_identifiers_cannot_escape_the_reference_directory(value):
    with pytest.raises(ValueError):
        s._reference_token(value)


def test_reference_decoder_preserves_nested_numeric_and_quantity_values():
    raw = s._reference_freeze({'tuple': [{'decimal': '1.234'}, {'quantity': {'decimal': '2'}, 'unit': 'kg'}]})
    result = s._reference_decode(raw)
    assert result == (D('1.234'), u.Q_(D(2), 'kg'))
    assert s._reference_decode((1, 2)) == [1, 2]


@pytest.mark.parametrize('section', ['unknown', '../assays'])
def test_unknown_reference_sections_are_rejected(section):
    with pytest.raises(ValueError, match='section'):
        s._reference_reference_document(section, 'anything')


@pytest.mark.parametrize('manifest_change,document_change,corrupt', [
    ({'schema_version': 99}, {}, False), ({'version': 'other'}, {}, False),
    ({}, {'schema_version': 99}, False), ({}, {'version': 'other'}, False),
    ({}, {}, True),
])
def test_reference_schema_and_checksum_validation(tmp_path, monkeypatch, manifest_change, document_change, corrupt):
    version = 'test-fixture'
    document = {'schema_version': 1, 'version': version, 'records': [], **document_change}
    payload = json.dumps(document).encode()
    manifest = {'schema_version': 1, 'version': version,
                'files': {'assays/probe.json': hashlib.sha256(payload).hexdigest()}, **manifest_change}
    for section in ('assays', 'standards'):
        (tmp_path / section / version).mkdir(parents=True)
    (tmp_path / 'standards' / version / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    (tmp_path / 'assays' / version / 'probe.json').write_bytes(payload + (b' ' if corrupt else b''))
    monkeypatch.setattr(s, 'REFERENCE_DIRECTORY', tmp_path)
    with pytest.raises(ValueError):
        s._reference_reference_document.__wrapped__('assays', 'probe', version)


def record():
    return {'id': 'probe', 'source': {'citation': 'independent test fixture'}, 'valid_from': '2020-01-01',
            'valid_to': '2020-12-31', 'units': {}, 'uncertainty': {'status': 'exact'},
            'value_kind': 'commercial_convention', 'data': {'args': (), 'kwargs': {}}}


@pytest.mark.parametrize('change', [{'id': None}, {'value_kind': 'invented'}, {'source': {}},
                                    {'uncertainty': {}}, {'valid_to': '2019-12-31'}])
def test_invalid_reference_records_are_rejected(monkeypatch, change):
    raw = record()
    if change == {'id': None}:
        del raw['id']
    else:
        raw.update(change)
    monkeypatch.setattr(s, '_reference_reference_document', lambda *args: {'records': [raw]})
    with pytest.raises(ValueError):
        s._reference_catalogue.__wrapped__('probe', 'test')


def test_duplicate_records_and_inclusive_validity_bounds(monkeypatch):
    monkeypatch.setattr(s, '_reference_reference_document', lambda *args: {'records': [record(), record()]})
    with pytest.raises(ValueError, match='duplicate'):
        s._reference_catalogue.__wrapped__('probe', 'test')
    monkeypatch.setattr(s, '_reference_reference_document', lambda *args: {'records': [record()]})
    catalogue = s._reference_catalogue.__wrapped__('probe', 'test')
    monkeypatch.setattr(s, '_reference_catalogue', lambda *args: catalogue)
    for when in (date(2020, 1, 1), '2020-12-31'):
        assert s.reference_record('probe', 'probe', as_of=when) is catalogue['probe']
    for when in ('2019-12-31', '2021-01-01'):
        with pytest.raises(ValueError, match='outside'):
            s.reference_record('probe', 'probe', as_of=when)
    monkeypatch.setattr(s, '_reference_catalogue', lambda *args: {'probe': replace(catalogue['probe'], valid_from=None)})
    with pytest.raises(ValueError, match='unknown'):
        s.reference_record('probe', 'probe', as_of='2020-06-01')


def test_construct_reference_overrides_and_unknown_standards():
    assay = s.construct_reference(u.CleanFuelAssay, 'alternative_fuels', 'CleanFuelAssay.hydrogen', overrides={'name': 'custom'})
    assert assay.name == 'custom' and assay.lhv_mj_per_kg == u.CleanFuelAssay.hydrogen().lhv_mj_per_kg
    with pytest.raises(ValueError, match='category'):
        _domain_standards.recommended_standards('invented')
