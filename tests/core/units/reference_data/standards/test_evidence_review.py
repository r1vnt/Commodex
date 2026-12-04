"""Synthetic review-schema tests do not themselves confer scientific verification."""
from copy import deepcopy
import hashlib
import json
import pytest
from tests.core.units.test_standards import _validate_reviewed_official_fixture


def example():
    fixture=dict(standard='synthetic schema example',edition='test edition',source='https://example.test/source',
        prepared_by='test-preparer',independent_review={'status':'approved','reviewer':'different-test-reviewer',
            'scope':'schema fixture only','reviewed_on':'2026-11-29'},cases=[{'api':'quantity','value':'1','unit':'m','target':'cm','expected':'100'}])
    fixture['cases_sha256']=hashlib.sha256(json.dumps(fixture['cases'],sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
    return fixture


def test_complete_review_schema_accepts_stable_checked_cases():
    _validate_reviewed_official_fixture(example(),'synthetic schema example')


@pytest.mark.parametrize('field,value',[('edition',None),('standard','other'),('source','http://example.test/source'),
    ('cases',[]),('cases_sha256','0'*64),('prepared_by','different-test-reviewer')])
def test_unidentified_unreviewed_or_modified_cases_are_rejected(field,value):
    fixture=example()
    fixture[field]=value
    with pytest.raises(ValueError): _validate_reviewed_official_fixture(fixture,'synthetic schema example')


@pytest.mark.parametrize('field,value',[('status','pending'),('reviewer',''),('scope',''),('reviewed_on','not-a-date')])
def test_review_signoff_requires_identity_scope_approval_and_date(field,value):
    fixture=example()
    fixture['independent_review'][field]=value
    with pytest.raises(ValueError): _validate_reviewed_official_fixture(fixture,'synthetic schema example')


def test_altering_any_reviewed_case_invalidates_the_reviewed_checksum():
    fixture=deepcopy(example())
    fixture['cases'][0]['expected']='99'
    with pytest.raises(ValueError,match='checksum'):
        _validate_reviewed_official_fixture(fixture,'synthetic schema example')
